// Car parameters recovered from public telemetry. Mirrors apex/sim/params.py exactly.
#pragma once

#include <algorithm>
#include <cmath>
#include <limits>

namespace apex {

struct CarParams {
    double p_eff;    // effective tractive power / mass, W/kg
    double k_drag;   // 0.5 * rho * CdA / mass, 1/m
    double c_roll;   // rolling + grade, m/s^2
    double mu_g;     // mechanical grip, m/s^2
    double mu_k;     // aero grip growth, 1/m
    double v_taper = std::numeric_limits<double>::infinity();  // m/s where power starts to fall
    double taper_slope = 0.0;                                  // W/kg lost per m/s above v_taper

    double power(double v) const {
        if (v <= v_taper) return p_eff;
        return std::max(p_eff - taper_slope * (v - v_taper), 0.0);
    }
    double accel(double v) const { return power(v) / v - k_drag * v * v - c_roll; }
    double grip(double v) const { return mu_g + mu_k * v * v; }

    // Top speed where power balances drag and rolling loss (bisection, 80 steps on [1, 200]).
    double v_max() const {
        double lo = 1.0, hi = 200.0;
        if (accel(hi) > 0) return hi;
        for (int i = 0; i < 80; ++i) {
            const double mid = 0.5 * (lo + hi);
            if (accel(mid) > 0) lo = mid; else hi = mid;
        }
        return 0.5 * (lo + hi);
    }
};

}  // namespace apex
