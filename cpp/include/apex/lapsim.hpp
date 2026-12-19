// Quasi-steady-state lap simulator. Mirrors apex/sim/lapsim.py::simulate.
#pragma once

#include <cstdint>
#include <vector>

#include "apex/car.hpp"

namespace apex {

enum class Limit : std::int8_t { Corner = 0, Power = 1, Traction = 2, Brake = 3 };

struct SimResult {
    std::vector<double> v;         // m/s on the input grid
    std::vector<double> v_corner;  // cornering limit, m/s
    std::vector<std::int8_t> limited_by;  // Limit codes
    double lap_time = 0.0;         // s
};

// s: distance grid [m], kappa: signed curvature [1/m]. The lap is closed.
SimResult simulate(const CarParams& p, const std::vector<double>& s, const std::vector<double>& kappa);

// Median of consecutive differences (numpy.median semantics: mean of the two middle values).
double median_step(const std::vector<double>& s);

}  // namespace apex
