"""apex.sim.calibrate: car parameters for the lap simulator come from telemetry.

See :func:`apex.analysis.car_model.reverse_engineer`, which returns
:class:`apex.sim.params.CarParams` ready for :func:`apex.sim.lapsim.simulate`.
"""

from apex.analysis.car_model import reverse_engineer

__all__ = ["reverse_engineer"]
