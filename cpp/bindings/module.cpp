// Python bindings: the module apex.sim._apex_native. Python wrappers live in apex/sim/native.py.
#include <pybind11/numpy.h>
#include <pybind11/pybind11.h>
#include <pybind11/stl.h>

#include "apex/car.hpp"
#include "apex/lapsim.hpp"
#include "apex/strategy.hpp"

namespace py = pybind11;
using namespace apex;

namespace {
std::vector<double> to_vec(const py::array_t<double, py::array::c_style | py::array::forcecast>& a) {
    return std::vector<double>(a.data(), a.data() + a.size());
}
template <class T>
py::array_t<T> to_array(const std::vector<T>& v) {
    py::array_t<T> out(static_cast<py::ssize_t>(v.size()));
    std::copy(v.begin(), v.end(), out.mutable_data());
    return out;
}
}  // namespace

PYBIND11_MODULE(_apex_native, m) {
    m.doc() = "Apex C++ simulation core (lap simulator and race-strategy engine)";

    py::class_<CarParams>(m, "CarParams")
        .def(py::init([](double p_eff, double k_drag, double c_roll, double mu_g, double mu_k,
                         double v_taper, double taper_slope) {
                 return CarParams{p_eff, k_drag, c_roll, mu_g, mu_k, v_taper, taper_slope};
             }),
             py::arg("p_eff"), py::arg("k_drag"), py::arg("c_roll"), py::arg("mu_g"), py::arg("mu_k"),
             py::arg("v_taper") = std::numeric_limits<double>::infinity(), py::arg("taper_slope") = 0.0)
        .def("power", &CarParams::power)
        .def("accel", &CarParams::accel)
        .def("grip", &CarParams::grip)
        .def_property_readonly("v_max", &CarParams::v_max);

    m.def(
        "simulate",
        [](const CarParams& p, const py::array_t<double, py::array::c_style | py::array::forcecast>& s,
           const py::array_t<double, py::array::c_style | py::array::forcecast>& kappa) {
            SimResult r;
            {
                const auto sv = to_vec(s);
                const auto kv = to_vec(kappa);
                py::gil_scoped_release release;
                r = simulate(p, sv, kv);
            }
            return py::make_tuple(to_array(r.v), r.lap_time, to_array(r.v_corner), to_array(r.limited_by));
        },
        py::arg("params"), py::arg("s"), py::arg("kappa"),
        "Returns (v [m/s], lap_time [s], v_corner [m/s], limited_by codes 0-3).");

    py::class_<TyreModel>(m, "TyreModel")
        .def(py::init([](double base, std::vector<double> offset, std::vector<double> deg,
                         std::vector<double> cliff, double fuel, double out_lap_penalty) {
                 if (offset.size() != deg.size() || cliff.size() != deg.size())
                     throw std::invalid_argument("offset, deg and cliff must have one entry per compound");
                 return TyreModel{base, std::move(offset), std::move(deg), std::move(cliff), fuel,
                                  out_lap_penalty};
             }),
             py::arg("base"), py::arg("offset"), py::arg("deg"), py::arg("cliff"), py::arg("fuel"),
             py::arg("out_lap_penalty"))
        .def("lap_time", &TyreModel::lap_time);

    m.def(
        "race_time",
        [](const TyreModel& t, const Stints& plan, double pit_loss, double start_age,
           const py::array_t<double, py::array::c_style | py::array::forcecast>& slow) {
            return race_time(t, plan, pit_loss, start_age, to_vec(slow));
        },
        py::arg("model"), py::arg("plan"), py::arg("pit_loss"), py::arg("start_age"), py::arg("slow"));

    m.def(
        "race_times_all",
        [](const TyreModel& t, int n_laps, int n_compounds, double pit_loss, int max_stops, int min_stint,
           int step, bool require_two) {
            Ranked r;
            {
                py::gil_scoped_release release;
                r = race_times_all(t, n_laps, n_compounds, pit_loss, max_stops, min_stint, step, require_two);
            }
            return py::make_tuple(r.plans, to_array(r.times));
        },
        py::arg("model"), py::arg("n_laps"), py::arg("n_compounds"), py::arg("pit_loss"), py::arg("max_stops"),
        py::arg("min_stint"), py::arg("step"), py::arg("require_two_compounds"));

    m.def("enumerate_plans", &enumerate_plans, py::arg("n_laps"), py::arg("n_compounds"),
          py::arg("max_stops"), py::arg("min_stint"), py::arg("step"), py::arg("require_two_compounds"));

    m.def(
        "race_times_matrix",
        [](const std::vector<TyreModel>& models, const std::vector<Stints>& plans, double pit_loss) {
            std::vector<double> t;
            {
                py::gil_scoped_release release;
                t = race_times_matrix(models, plans, pit_loss);
            }
            py::array_t<double> out({static_cast<py::ssize_t>(models.size()), static_cast<py::ssize_t>(plans.size())});
            std::copy(t.begin(), t.end(), out.mutable_data());
            return out;
        },
        py::arg("models"), py::arg("plans"), py::arg("pit_loss"),
        "Race time [s] of every plan under every model, shape (models, plans).");

    m.def(
        "safety_car_runs",
        [](const TyreModel& t, int c1, int n1, int c2, int n_laps, double pit_loss, double hazard,
           int sc_length, double factor, int lo, int hi, int n_sims,
           const py::array_t<double, py::array::c_style | py::array::forcecast>& uniforms) {
            ScRuns r;
            {
                const auto u = to_vec(uniforms);
                py::gil_scoped_release release;
                r = safety_car_runs(t, c1, n1, c2, n_laps, pit_loss, hazard, sc_length, factor, lo, hi,
                                    n_sims, u);
            }
            return py::make_tuple(to_array(r.fixed), to_array(r.flexible), r.used, r.uniforms_used);
        },
        py::arg("model"), py::arg("c1"), py::arg("n1"), py::arg("c2"), py::arg("n_laps"), py::arg("pit_loss"),
        py::arg("hazard"), py::arg("sc_length"), py::arg("sc_lap_time_factor"), py::arg("lo"), py::arg("hi"),
        py::arg("n_sims"), py::arg("uniforms"));
}
