#include "apex/lapsim.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace apex {

double median_step(const std::vector<double>& s) {
    if (s.size() < 2) throw std::invalid_argument("need at least two grid points");
    std::vector<double> d(s.size() - 1);
    for (std::size_t i = 1; i < s.size(); ++i) d[i - 1] = s[i] - s[i - 1];
    const std::size_t m = d.size();
    std::sort(d.begin(), d.end());
    return (m % 2) ? d[m / 2] : 0.5 * (d[m / 2 - 1] + d[m / 2]);
}

SimResult simulate(const CarParams& p, const std::vector<double>& s, const std::vector<double>& kappa) {
    const std::size_t n = s.size();
    if (kappa.size() != n) throw std::invalid_argument("s and kappa must have the same length");
    const double ds = median_step(s);
    const double v_top = p.v_max();

    SimResult out;
    out.v_corner.resize(n);
    for (std::size_t i = 0; i < n; ++i) {
        const double denom = std::fabs(kappa[i]) - p.mu_k;
        double vc = denom > 0 ? std::sqrt(p.mu_g / std::max(denom, 1e-12)) : v_top;
        out.v_corner[i] = std::min(vc, v_top);
    }

    // Two laps so the closed lap starts from a settled speed; the second is kept.
    const std::size_t m = 2 * n;
    auto vc2 = [&](std::size_t i) { return out.v_corner[i % n]; };
    std::vector<double> fwd(m), bwd(m);
    std::vector<std::int8_t> why_f(m);
    fwd[0] = vc2(0);
    why_f[0] = static_cast<std::int8_t>(Limit::Corner);
    for (std::size_t i = 1; i < m; ++i) {
        const double v = std::max(fwd[i - 1], 1.0);
        const double a_pow = p.accel(v);
        const double a_tr = p.grip(v);
        const double a = std::min(a_pow, a_tr);
        const double nxt = std::sqrt(std::max(v * v + 2 * a * ds, 1.0));
        if (nxt >= vc2(i)) {
            fwd[i] = vc2(i);
            why_f[i] = static_cast<std::int8_t>(Limit::Corner);
        } else {
            fwd[i] = nxt;
            why_f[i] = static_cast<std::int8_t>(a_pow <= a_tr ? Limit::Power : Limit::Traction);
        }
    }
    bwd[m - 1] = fwd[m - 1];
    for (std::size_t k = m - 1; k-- > 0;) {
        const double v = bwd[k + 1];
        const double dec = p.grip(v) + p.k_drag * v * v + p.c_roll;
        bwd[k] = std::min(fwd[k], std::sqrt(v * v + 2 * dec * ds));
    }

    out.v.assign(bwd.begin() + static_cast<std::ptrdiff_t>(n), bwd.end());
    out.limited_by.resize(n);
    for (std::size_t i = 0; i < n; ++i) {
        out.limited_by[i] = bwd[n + i] < fwd[n + i] - 1e-9 ? static_cast<std::int8_t>(Limit::Brake) : why_f[n + i];
    }
    double t = 0.0;
    for (std::size_t i = 0; i < n; ++i) {
        const double vm = 0.5 * (out.v[i] + out.v[(i + 1) % n]);
        t += ds / std::max(vm, 1e-6);
    }
    out.lap_time = t;
    return out;
}

}  // namespace apex
