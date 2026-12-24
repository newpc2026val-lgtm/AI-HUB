"""Temperature preferences. Sensor data and statistics stay in Celsius."""
def thermal_prefs(portal):
    window=getattr(portal,"window",None)
    cfg=getattr(getattr(window,"hub",None),"config",None)
    if cfg is None:
        return "C",.9,True
    unit="F" if cfg.get("thermal_unit")=="F" else "C"
    cadence=cfg.get("thermal_refresh")
    interval=1.5 if cadence=="balanced" else 2.5 if cadence=="calm" else .9
    return unit,interval,cfg.get("thermal_graph")!="hide"

def temperature(value,unit):
    return value*1.8+32 if value is not None and unit=="F" else value


def thermal_cpu_source(portal):
    """CPU readings come only from the reviewed PawnIO driver path (Hub CPU Sensors).

    Older builds allowed selecting Core Temp shared memory; that option is gone,
    and a saved 'coretemp' value is ignored so data never comes from another app.
    """
    return "hub"
