import json
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from lnst.Common.IpAddress import ipaddress
from lnst.Controller.RecipeResults import MeasurementResult
from lnst.Controller.RunSummaryFormatters import JsonRunSummaryFormatter
from lnst.RecipeCommon.Perf.Evaluators.BaselineEvaluator import BaselineEvaluator
from lnst.RecipeCommon.Perf.Measurements.BaseCPUMeasurement import BaseCPUMeasurement
from lnst.RecipeCommon.Perf.Measurements.BaseFlowMeasurement import (
    BaseFlowMeasurement,
    Flow,
)
from lnst.RecipeCommon.Perf.Measurements.ForwardingMeasurement import (
    ForwardingMeasurement,
)
from lnst.RecipeCommon.Perf.Measurements.IperfFlowMeasurement import (
    IperfFlowMeasurement,
)
from lnst.RecipeCommon.Perf.Measurements.NeperFlowMeasurement import (
    NeperFlowMeasurement,
)
from lnst.RecipeCommon.Perf.Measurements.RDMABandwidthMeasurement import (
    RDMABandwidthMeasurement,
)
from lnst.RecipeCommon.Perf.Measurements.Results import (
    AggregatedCPUMeasurementResults,
    AggregatedFlowMeasurementResults,
    AggregatedRDMABandwidthMeasurementResults,
    CPUMeasurementResults,
    FlowMeasurementResults,
    RDMABandwidthMeasurementResults,
)
from lnst.RecipeCommon.Perf.Measurements.Results.AggregatedForwardingMeasurementResults import (
    AggregatedForwardingMeasurementResults,
)
from lnst.RecipeCommon.Perf.Measurements.Results.AggregatedTcRunMeasurementResults import (
    AggregatedTcRunMeasurementResults,
)
from lnst.RecipeCommon.Perf.Measurements.Results.AggregatedXDPBenchMeasurementResults import (
    AggregatedXDPBenchMeasurementResults,
)
from lnst.RecipeCommon.Perf.Measurements.Results.AggregatedXDPRedirectCPUMeasurementResults import (
    AggregatedXDPRedirectCPUMeasurementResults,
)
from lnst.RecipeCommon.Perf.Measurements.StatCPUMeasurement import StatCPUMeasurement
from lnst.RecipeCommon.Perf.Measurements.TcRunMeasurement import TcRunMeasurement
from lnst.RecipeCommon.Perf.Measurements.TRexFlowMeasurement import TRexFlowMeasurement
from lnst.RecipeCommon.Perf.Measurements.XDPBenchMeasurement import XDPBenchMeasurement
from lnst.RecipeCommon.Perf.Measurements.XDPRedirectCPUMeasurement import (
    XDPRedirectCPUMeasurement,
)
from lnst.RecipeCommon.Perf.Results import (
    ParallelPerfResult,
    PerfInterval,
    SequentialPerfResult,
)


@dataclass(frozen=True)
class _FakeNs:
    hostid: str
    name: str | None = None
    hostname: str = ""


def _ns(hostid: str, name: str | None = None, hostname: str | None = None) -> _FakeNs:
    return _FakeNs(hostid=hostid, name=name, hostname=hostname or f"{hostid}.example.com")


def _nic(dev_id: str, name: str = "enp5s0f0", host: _FakeNs | None = None) -> SimpleNamespace:
    return SimpleNamespace(_id=dev_id, name=name, host=host or _ns("host1"))


def _interval(value: float, unit: str, duration: float = 10.0) -> SequentialPerfResult:
    return SequentialPerfResult([PerfInterval(value=value, duration=duration, unit=unit, timestamp=100)])


def _parallel(value: float, unit: str, duration: float = 10.0) -> ParallelPerfResult:
    return ParallelPerfResult([_interval(value, unit, duration)])


def _make_flow(**overrides) -> Flow:
    defaults = {
        "type": "tcp_stream",
        "generator": _ns("host1"),
        "generator_nic": _nic("eth0", name="enp5s0f0"),
        "generator_bind": ipaddress("192.168.101.1/24"),
        "generator_port": 12000,
        "receiver": _ns("host2"),
        "receiver_nic": _nic("eth0", name="enp5s0f1"),
        "receiver_bind": ipaddress("192.168.101.2/24"),
        "receiver_port": 12000,
        "msg_size": 16384,
        "duration": 60,
        "parallel_streams": 1,
    }
    defaults.update(overrides)
    return Flow(**defaults)


def _make_flow_results(measurement, flow: Flow) -> AggregatedFlowMeasurementResults:
    res = AggregatedFlowMeasurementResults(measurement=measurement, flow=flow)
    res.generator_results = _parallel(9e9, "bits")
    res.generator_cpu_stats = _parallel(50.0, "cpu_percent")
    res.receiver_results = _parallel(8.9e9, "bits")
    res.receiver_cpu_stats = _parallel(40.0, "cpu_percent")
    return res


def _format(results: list[MeasurementResult]) -> list[dict]:
    run = SimpleNamespace(results=results, exception=None)
    return json.loads(JsonRunSummaryFormatter().format_run(run))


class _FakeRecipe:
    def __init__(self) -> None:
        self.results: list[MeasurementResult] = []

    def add_custom_result(self, result: MeasurementResult) -> None:
        self.results.append(result)


class TestFlowLabels:
    def test_standard_ipv4_flow_label(self):
        flow = _make_flow()
        assert flow.label == "tcp_stream 16384 ipv4 host1.eth0->host2.eth0:12000"

    def test_ipv6_and_netns_flow_label(self):
        flow = _make_flow(
            type="udp_stream",
            msg_size=1400,
            generator=_ns("host1", "ns1"),
            generator_nic=_nic("vlan0"),
            generator_bind=ipaddress("fc00:0:0:1::1/64"),
            receiver=_ns("host2"),
            receiver_nic=_nic("vlan0"),
            receiver_bind=ipaddress("fc00:0:0:1::2/64"),
        )
        assert flow.label == "udp_stream 1400 ipv6 host1/ns1.vlan0->host2.vlan0:12000"

    def test_aggregate_flow_uses_fixed_label(self):
        flow = _make_flow(aggregated_flow=True)
        assert flow.label == "aggregate"

    def test_different_pair_subnets_produce_same_label(self):
        pair_a_v4 = _make_flow(
            generator_bind=ipaddress("192.168.10.1/24"),
            receiver_bind=ipaddress("192.168.10.2/24"),
        )
        pair_b_v4 = _make_flow(
            generator_bind=ipaddress("192.168.20.1/24"),
            receiver_bind=ipaddress("192.168.20.2/24"),
        )
        assert pair_a_v4.label == pair_b_v4.label

        pair_a_v6 = _make_flow(
            generator_bind=ipaddress("fd00:0:1000::1/64"),
            receiver_bind=ipaddress("fd00:0:1000::2/64"),
        )
        pair_b_v6 = _make_flow(
            generator_bind=ipaddress("fd00:0:2000::1/64"),
            receiver_bind=ipaddress("fd00:0:2000::2/64"),
        )
        assert pair_a_v6.label == pair_b_v6.label
        assert pair_a_v4.label != pair_a_v6.label

    def test_dict_bind_ignores_machine_specific_mac_pci_and_subnet(self):
        flow_a = _make_flow(
            type="pvp_loop_rate",
            msg_size=64,
            generator_port=None,
            receiver_port=None,
            generator_nic=_nic("eth0", name="enp1s0f0"),
            receiver_nic=_nic("eth0", name="enp2s0f0"),
            generator_bind={
                "mac_addr": "aa:bb:cc:dd:ee:01",
                "pci_addr": "0000:01:00.0",
                "ip_addr": ipaddress("192.168.10.1/24"),
            },
            receiver_bind={
                "mac_addr": "aa:bb:cc:dd:ee:02",
                "pci_addr": "0000:02:00.0",
                "ip_addr": ipaddress("192.168.10.2/24"),
            },
        )
        flow_b = _make_flow(
            type="pvp_loop_rate",
            msg_size=64,
            generator_port=None,
            receiver_port=None,
            generator_nic=_nic("eth0", name="ens3f0"),
            receiver_nic=_nic("eth0", name="ens4f0"),
            generator_bind={
                "mac_addr": "11:22:33:44:55:01",
                "pci_addr": "0000:81:00.0",
                "ip_addr": ipaddress("192.168.20.1/24"),
            },
            receiver_bind={
                "mac_addr": "11:22:33:44:55:02",
                "pci_addr": "0000:82:00.0",
                "ip_addr": ipaddress("192.168.20.2/24"),
            },
        )
        assert flow_a.label == flow_b.label == "pvp_loop_rate 64 ipv4 host1.eth0->host2.eth0"

    def test_reordered_ovsdpdk_flows_keep_their_labels(self):
        flow1 = _make_flow(
            type="pvp_loop_rate",
            msg_size=64,
            generator_port=None,
            receiver_port=None,
            generator_nic=_nic("eth0"),
            receiver_nic=_nic("eth0"),
            generator_bind={"mac_addr": "00:00:00:00:00:01", "ip_addr": ipaddress("192.168.1.1/24")},
            receiver_bind={"mac_addr": "00:00:00:00:00:02", "ip_addr": ipaddress("192.168.1.2/24")},
        )
        flow2 = _make_flow(
            type="pvp_loop_rate",
            msg_size=64,
            generator_port=None,
            receiver_port=None,
            generator_nic=_nic("eth1"),
            receiver_nic=_nic("eth1"),
            generator_bind={"mac_addr": "00:00:00:00:00:03", "ip_addr": ipaddress("192.168.1.3/24")},
            receiver_bind={"mac_addr": "00:00:00:00:00:04", "ip_addr": ipaddress("192.168.1.4/24")},
        )
        assert flow1.label != flow2.label
        assert [f.label for f in [flow2, flow1]] == [flow2.label, flow1.label]

    def test_parallel_processes_distinguish_by_receiver_port_only(self):
        flow1 = _make_flow(generator_port=12000, receiver_port=12000)
        flow1_other_cport = _make_flow(generator_port=None, receiver_port=12000)
        flow2 = _make_flow(generator_port=12001, receiver_port=12001)
        assert flow1.label == flow1_other_cport.label
        assert flow1.label != flow2.label

    def test_non_flow_object_returns_empty_metadata(self):
        res = FlowMeasurementResults(measurement=Mock(), measurement_success=True, flow="")
        assert res.metric_metadata == {}

    def test_baseline_evaluator_inherits_flow_metric_metadata(self):
        flow = _make_flow()
        meas = Mock(spec=IperfFlowMeasurement)
        current = _make_flow_results(meas, flow)
        baseline = _make_flow_results(meas, flow)

        evaluator = BaselineEvaluator()
        evaluator.get_threshold = lambda _b, _m: 5.0
        comparison = evaluator.compare_metrics_with_threshold(current, baseline, "generator_results")
        assert comparison.metric_metadata == {"flow": flow.label}
        assert comparison.measurement_type == "IperfFlowMeasurement"


class TestMeasurementJsonMetadata:
    @pytest.mark.parametrize(
        "meas_cls,expected_class",
        [
            (IperfFlowMeasurement, "IperfFlowMeasurement"),
            (NeperFlowMeasurement, "NeperFlowMeasurement"),
            (TRexFlowMeasurement, "TRexFlowMeasurement"),
        ],
    )
    def test_flow_measurements_and_aggregate(self, meas_cls, expected_class):
        recipe = _FakeRecipe()
        meas = Mock(spec=meas_cls)
        flow1 = _make_flow(generator_port=12000, receiver_port=12000)
        flow2 = _make_flow(generator_port=12001, receiver_port=12001)

        res1 = _make_flow_results(meas, flow1)
        res2 = _make_flow_results(meas, flow2)
        agg = _make_flow_results(meas, _make_flow(aggregated_flow=True))

        BaseFlowMeasurement._report_flow_results(recipe, res1)
        BaseFlowMeasurement._report_flow_results(recipe, res2)
        BaseFlowMeasurement._report_flow_results(recipe, agg)

        blocks = _format(recipe.results)
        assert len(blocks) == 3
        for block, expected_label in zip(blocks, [flow1.label, flow2.label, "aggregate"], strict=True):
            assert block["type"] == "measurement"
            assert block["measurement_type"] == "flow"
            assert block["measurement_class"] == expected_class
            assert set(block["data"].keys()) == {
                "generator_results",
                "generator_cpu_stats",
                "receiver_results",
                "receiver_cpu_stats",
            }
            assert block["metric_metadata"] == {metric: {"flow": expected_label} for metric in block["data"]}
            assert block["units"] == {
                "generator_results": "bits",
                "generator_cpu_stats": "cpu_percent",
                "receiver_results": "bits",
                "receiver_cpu_stats": "cpu_percent",
            }
            assert block["hosts"] == {
                "host1": "host1.example.com",
                "host2": "host2.example.com",
            }

    def test_cpu_measurement_includes_host_metadata_and_unit(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=StatCPUMeasurement)

        cpu_results = []
        for hostid, util in [("host1", 600.0), ("host2", 700.0)]:
            host = _ns(hostid)
            raw_agg = CPUMeasurementResults(meas, True, host, "cpu")
            raw_agg.utilization = _interval(util, "time units")
            agg = AggregatedCPUMeasurementResults(meas, host, "cpu")
            agg.add_results(raw_agg)

            raw_core = CPUMeasurementResults(meas, True, host, "cpu0")
            raw_core.utilization = _interval(util / 2, "time units")
            per_core = AggregatedCPUMeasurementResults(meas, host, "cpu0")
            per_core.add_results(raw_core)

            cpu_results.extend([per_core, agg])

        BaseCPUMeasurement.report_results(recipe, cpu_results)
        blocks = _format(recipe.results)
        assert len(blocks) == 2
        assert blocks[0]["measurement_type"] == "cpu"
        assert blocks[0]["measurement_class"] == "StatCPUMeasurement"
        assert blocks[0]["metric_metadata"] == {"utilization": {"host": "host1", "cpu": "cpu"}}
        assert blocks[0]["units"] == {"utilization": "time units"}
        assert blocks[0]["hosts"] == {"host1": "host1.example.com"}
        assert blocks[1]["metric_metadata"] == {"utilization": {"host": "host2", "cpu": "cpu"}}
        assert blocks[1]["hosts"] == {"host2": "host2.example.com"}

    def test_tc_measurement_metadata(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=TcRunMeasurement, num_instances=1)
        res = AggregatedTcRunMeasurementResults(measurement=meas, device=_nic("eth0"))
        res.rule_install_rate = _parallel(50000.0, "rules")

        TcRunMeasurement.report_results(recipe, [res])
        [block] = _format(recipe.results)
        assert block["measurement_type"] == "tc"
        assert block["measurement_class"] == "TcRunMeasurement"
        assert block["metric_metadata"] == {}
        assert block["units"] == {"rule_install_rate": "rules"}
        assert block["hosts"] == {"host1": "host1.example.com"}
        assert block["data"] == {"rule_install_rate": 5000.0}

    def test_rdma_measurement_metadata(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=RDMABandwidthMeasurement)
        flow = _make_flow(type="ib_send_bw", msg_size=65536, generator_port=None, receiver_port=None)
        raw = RDMABandwidthMeasurementResults(measurement=meas, measurement_success=True, flow=flow)
        raw.bandwidth = PerfInterval(value=10000.0, duration=10.0, unit="MiB", timestamp=100)
        res = AggregatedRDMABandwidthMeasurementResults(measurement=meas, flow=flow)
        res.add_results(raw)

        RDMABandwidthMeasurement.report_results(recipe, [res])
        [block] = _format(recipe.results)
        assert block["measurement_type"] == "rdma-bandwidth"
        assert block["measurement_class"] == "RDMABandwidthMeasurement"
        assert block["metric_metadata"] == {"bandwidth": {"flow": flow.label}}
        assert block["units"] == {"bandwidth": "MiB"}
        assert block["hosts"] == {"host1": "host1.example.com", "host2": "host2.example.com"}

    def test_xdp_bench_measurement_metadata(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=XDPBenchMeasurement)
        flow = _make_flow(type="xdp_drop", msg_size=64, generator_port=None, receiver_port=None)
        res = AggregatedXDPBenchMeasurementResults(measurement=meas, flow=flow)
        res.generator_results = _parallel(1e7, "packets")
        res.receiver_results = _parallel(9e6, "packets")

        XDPBenchMeasurement.report_results(recipe, [res])
        [block] = _format(recipe.results)
        assert block["measurement_type"] == "xdp-bench"
        assert block["measurement_class"] == "XDPBenchMeasurement"
        assert block["metric_metadata"] == {
            "generator_results": {"flow": flow.label},
            "receiver_results": {"flow": flow.label},
        }
        assert block["units"] == {"generator_results": "packets", "receiver_results": "packets"}
        assert block["hosts"] == {"host1": "host1.example.com", "host2": "host2.example.com"}

    def test_xdp_redirect_cpu_measurement_metadata(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=XDPRedirectCPUMeasurement)
        flow = _make_flow(type="xdp_redirect_cpu", msg_size=64, generator_cpupin=[1], receiver_cpupin=[2])
        res = AggregatedXDPRedirectCPUMeasurementResults(measurement=meas, flows=[flow])
        res.generator_results = _parallel(1e7, "packets")
        res.receiver_results = _parallel(8e6, "packets")
        res.forwarded_results = _parallel(9e6, "packets")

        XDPRedirectCPUMeasurement.report_results(recipe, [res])
        [block] = _format(recipe.results)
        assert block["measurement_type"] == "xdp-redirect-cpu"
        assert block["measurement_class"] == "XDPRedirectCPUMeasurement"
        assert block["metric_metadata"] == {
            "generator_results": {"flow": "aggregate"},
            "receiver_results": {"flow": "aggregate"},
            "forwarded_results": {"flow": "aggregate"},
        }
        assert block["units"] == {
            "generator_results": "packets",
            "receiver_results": "packets",
            "forwarded_results": "packets",
        }
        assert block["hosts"] == {"host1": "host1.example.com", "host2": "host2.example.com"}

    def test_forwarding_measurement_metadata(self):
        recipe = _FakeRecipe()
        meas = Mock(spec=ForwardingMeasurement)
        flow = _make_flow(
            type="forwarding",
            msg_size=64,
            receiver=_ns("host1", "ns1"),
            generator_cpupin=[1],
            receiver_cpupin=[2],
        )
        flow.forwarder_rx_nic = _nic("eth0", host=_ns("host2"), name="enp5s0f0")
        flow.forwarder_tx_nic = _nic("eth1", host=_ns("host2"), name="enp5s0f1")
        res = AggregatedForwardingMeasurementResults(measurement=meas, flows=[flow])
        res.generator_results = _parallel(1e7, "packets")
        res.receiver_results = _interval(9e6, "packets")
        res.forwarder_rx_results = _interval(9.5e6, "packets")
        res.forwarder_tx_results = _interval(9.2e6, "packets")

        ForwardingMeasurement.report_results(recipe, [res])
        [block] = _format(recipe.results)
        assert block["measurement_type"] == "forwarding"
        assert block["measurement_class"] == "ForwardingMeasurement"
        assert block["metric_metadata"] == {}
        assert block["units"] == {
            "generator_results": "packets",
            "receiver_results": "packets",
            "forwarder_rx_results": "packets",
            "forwarder_tx_results": "packets",
        }
        assert block["hosts"] == {"host1": "host1.example.com", "host2": "host2.example.com"}

    def test_ping_and_linuxperf_unchanged_without_measurement_results(self):
        blocks = _format(
            [
                MeasurementResult("ping", data={"rate": 100}),
                MeasurementResult("linuxperf"),
            ]
        )
        assert blocks == [
            {"result": "PASS", "type": "measurement", "measurement_type": "ping", "data": {"rate": 100}},
            {"result": "PASS", "type": "measurement", "measurement_type": "linuxperf", "data": {}},
        ]
