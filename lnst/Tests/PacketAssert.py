import re
import os
import shlex
import logging
import subprocess
import signal
import tempfile
from lnst.Common.Parameters import (
    StrParam,
    ListParam,
    DeviceParam,
    ChoiceParam,
    DictParam,
)
from lnst.Common.Utils import is_installed
from lnst.Tests.BaseTestModule import BaseTestModule


class PacketAssert(BaseTestModule):
    interface = DeviceParam(mandatory=True)
    p_filter = StrParam(default="")
    grep_for = ListParam(default=[])
    tool = ChoiceParam(
        type=StrParam, choices={"tcpdump", "tshark"}, default="tcpdump"
    )
    tool_config = DictParam(default={})

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._grep_exprs = []
        self._p_recv = 0

    def _prepare_grep_exprs(self):
        for expr in self.params.grep_for:
            if expr is not None:
                self._grep_exprs.append(expr)

    def _compose_cmd(self, capture_path):
        if self.params.tool == "tshark":
            return self._compose_tshark_capture_cmd(capture_path)
        return self._compose_tcpdump_cmd()

    def _compose_tcpdump_cmd(self):
        cmd = "tcpdump"
        if not self.params.tool_config.get("promiscuous", False):
            cmd += " -p"
        iface = self.params.interface.name
        filt = self.params.p_filter
        cmd += ' -nn -U -i %s "%s"' % (iface, filt)

        return cmd

    def _compose_tshark_capture_cmd(self, capture_path):
        tool_config = self.params.tool_config
        cmd = ["tshark"]
        if not tool_config.get("promiscuous", False):
            cmd.append("-p")
        cmd += ["-n", "-i", self.params.interface.name, "-w", capture_path]
        if self.params.p_filter:
            cmd += ["-f", self.params.p_filter]

        return shlex.join(cmd)

    def _process_tshark_capture(self, capture_path):
        full_output = self._read_tshark_capture(capture_path)
        if full_output is None:
            return None
        logging.debug(f"Complete unfiltered capture:\n{full_output}")

        display_filter = self.params.tool_config.get("display_filter", "")
        if not display_filter:
            return full_output
        return self._read_tshark_capture(capture_path, display_filter)

    def _read_tshark_capture(self, capture_path, display_filter=""):
        cmd = ["tshark", "-n", "-r", capture_path]
        for decode_rule in self.params.tool_config.get("decode_as", []):
            cmd += ["-d", decode_rule]
        if display_filter:
            cmd += ["-Y", display_filter]
        logging.debug(f"reading capture: {shlex.join(cmd)}")

        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode != 0:
            self._res_data["msg"] = (
                f"tshark failed to read capture file: {result.stderr}"
            )
            logging.error(self._res_data["msg"])
            return None
        return result.stdout

    def _check_line(self, line):
        if line != "":
            for exp in self._grep_exprs:
                if not re.search(exp, line):
                    return
            self._p_recv += 1

    def run(self):
        self._res_data = {}
        if not is_installed(self.params.tool):
            self._res_data["msg"] = (
                f"{self.params.tool} is not installed on this machine!"
            )
            logging.error(self._res_data["msg"])
            return False

        self._prepare_grep_exprs()

        with tempfile.TemporaryDirectory() as tmpdir:
            capture_path = os.path.join(tmpdir, "capture.pcapng")
            cmd = self._compose_cmd(capture_path)
            logging.debug("compiled command: {}".format(cmd))

            stdout_path = os.path.join(tmpdir, "stdout")
            stderr_path = os.path.join(tmpdir, "stderr")
            with (
                open(stdout_path, "wb") as stdout_file,
                open(stderr_path, "wb") as stderr_file,
            ):
                # tcpdump itself handles SIGINT by flushing its output and
                # exiting. The capture output is stored in files and read only
                # after tcpdump exits, so nothing that was already printed can
                # be lost when the capture is stopped.
                old_handler = signal.signal(signal.SIGINT, signal.SIG_IGN)
                try:
                    packet_assert_process = subprocess.Popen(
                        cmd,
                        shell=True,
                        stdout=stdout_file,
                        stderr=stderr_file,
                        close_fds=True,
                    )
                    packet_assert_process.wait()
                finally:
                    signal.signal(signal.SIGINT, old_handler)

            with open(stdout_path, "rb") as stdout_file:
                stdout = stdout_file.read().decode()
            with open(stderr_path, "rb") as stderr_file:
                stderr = stderr_file.read().decode()

            if (
                self.params.tool == "tshark"
                and packet_assert_process.returncode == 0
            ):
                stdout = self._process_tshark_capture(capture_path)
                if stdout is None:
                    return False

        self._res_data["stderr"] = stderr
        self._res_data["stdout"] = stdout
        # tcpdump always reports information to stderr, there may be actual
        # errors but also just generic debug information
        logging.debug(self._res_data["stderr"])
        logging.debug(self._res_data["stdout"])

        for line in stdout.split("\n"):
            self._check_line(line)

        logging.debug("Capturing finised. Received %d packets." % self._p_recv)
        self._res_data["p_recv"] = self._p_recv

        if packet_assert_process.returncode != 0:
            return False
        else:
            return True
