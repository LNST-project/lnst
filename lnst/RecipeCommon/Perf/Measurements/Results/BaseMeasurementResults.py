from lnst.RecipeCommon.Perf.Measurements.BaseMeasurement import BaseMeasurement


class BaseMeasurementResults(object):
    def __init__(self, measurement: BaseMeasurement, measurement_success=True, warmup=0):
        self._measurement = measurement
        self._measurement_success = measurement_success
        self._warmup_duration = warmup

    @property
    def measurement(self) -> BaseMeasurement:
        return self._measurement

    @property
    def measurement_success(self) -> bool:
        return self._measurement_success

    @property
    def warmup_duration(self):
        return self._warmup_duration

    @property
    def metrics(self) -> list[str]:
        return []

    @property
    def hosts(self) -> dict[str, str]:
        return {}

    @staticmethod
    def _hosts_from(*hosts) -> dict[str, str]:
        return {
            host.hostid: host.hostname
            for host in hosts
            if getattr(host, "hostid", None) and getattr(host, "hostname", None)
        }

    @property
    def measurement_metadata(self) -> dict:
        return {}

    @property
    def metric_metadata(self) -> dict:
        metadata = {}
        for metric in self.metrics:
            entry = {}
            if unit := getattr(getattr(self, metric, None), "unit", None):
                entry["unit"] = unit
            metadata[metric] = entry
        return metadata

    def align_data(self, start, end):
        return self

    def describe(self):
        return ""
