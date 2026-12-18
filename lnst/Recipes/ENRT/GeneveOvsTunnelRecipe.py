from lnst.Common.IpAddress import (
    AF_INET,
    ipaddress,
    Ip4Address,
    Ip6Address,
    interface_addresses,
)
from lnst.Common.Parameters import (
    Param,
    IPv4NetworkParam,
)
from lnst.RecipeCommon.Ping.PingEndpoints import PingEndpoints
from lnst.RecipeCommon.PacketAssert import PacketAssertConf
from lnst.Devices import OvsBridgeDevice, RemoteDevice
from lnst.Recipes.ENRT.BaseTunnelRecipe import BaseTunnelRecipe
from lnst.Recipes.ENRT.BaseEnrtRecipe import EnrtConfiguration
from lnst.Recipes.ENRT.ConfigMixins.OffloadSubConfigMixin import (
    OffloadSubConfigMixin,
)
from lnst.Recipes.ENRT.ConfigMixins.PauseFramesHWConfigMixin import (
    PauseFramesHWConfigMixin,
)
from lnst.Recipes.ENRT.RecipeReqs import SimpleNetworkReq

GENEVE_VNI = 1234


class GeneveOvsTunnelRecipe(
    PauseFramesHWConfigMixin, OffloadSubConfigMixin, SimpleNetworkReq, BaseTunnelRecipe
):
    """
    This class implements a recipe that configures a simple Geneve tunnel using
    OpenVSwitch between two hosts.

    .. code-block:: none

                            .--------.
                 .----------| switch |-------.
                 |          '--------'       |
                 |                           |
         .-------|----------.        .-------|----------.
         |    .--'-.        |        |    .--'-.        |
         |    |eth0|        |        |    |eth0|        |
         |    '----'        |        |    '----'        |
         | .----| |-------. |        | .----| |-------. |
         | |    | |   OvS | |        | |    | |   OvS | |
         | |    | |       | |        | |    | |       | |
         | | ---' '---    | |        | | ---' '---    | |
         | | gnv tunnel   | |        | | gnv tunnel   | |
         | | ----------   | |        | | ----------   | |
         | '--------------' |        | '--------------' |
         |                  |        |                  |
         |      host1       |        |       host2      |
         '------------------'        '------------------'

    The actual test machinery is implemented in the :any:`BaseEnrtRecipe` class.

    The test wide configuration is implemented in the :any:`BaseTunnelRecipe`
    class.
    """

    offload_combinations = Param(
        default=(
            dict(gro="on", gso="on", tso="on"),
            dict(gro="off", gso="on", tso="on"),
            dict(gro="on", gso="off", tso="off"),
            dict(gro="on", gso="on", tso="off"),
        )
    )

    net_ipv4 = IPv4NetworkParam(default="192.168.101.0/24")

    def configure_underlying_network(self, config: EnrtConfiguration) -> tuple[RemoteDevice, RemoteDevice]:
        """
        The underlying network for the tunnel consists of the Ethernet
        devices on the matched hosts.
        """
        host1, host2 = self.matched.host1, self.matched.host2
        ipv4_addr = interface_addresses(self.params.net_ipv4)
        for device in [host1.eth0, host2.eth0]:
            config.configure_and_track_ip(device, next(ipv4_addr))
            device.up()

        return (host1.eth0, host2.eth0)

    def create_tunnel(
        self,
        config: EnrtConfiguration,
        tunnel_endpoints: tuple[RemoteDevice, RemoteDevice],
    ) -> tuple[RemoteDevice, RemoteDevice]:
        """
        OvS bridges are created on each of the matched hosts with two ports.
        One port as an integration port and another port of type Geneve acting
        as a tunnel interface connecting tunneled networks.

        Integration ports are configured with IPv4 and IPv6 addresses
        of the tunneled networks.
        """
        endpoint1, endpoint2 = tunnel_endpoints
        m1 = endpoint1.netns
        m2 = endpoint2.netns

        for i, (host, endpoint) in enumerate([(m1, endpoint2), (m2, endpoint1)], 1):
            host.br0 = OvsBridgeDevice()
            host.int0 = host.br0.port_add(interface_options={"type": "internal"})
            config.configure_and_track_ip(host.int0, ipaddress(f"192.168.200.{i}/24"))
            config.configure_and_track_ip(host.int0, ipaddress(f"fc00::{i}/64"))

            remote_ip = config.ips_for_device(endpoint)[0]
            host.br0.tunnel_add(
                "geneve", {"options:remote_ip": remote_ip, "options:key": GENEVE_VNI}
            )

            host.br0.up()
            host.int0.up()

        return (m1.int0, m2.int0)

    def generate_ping_endpoints(self, config):
        """
        The ping endpoints for this recipe are simply the tunnel endpoints

        Returned as::

            [PingEndpoints(self.matched.host1.int0, self.matched.host2.int0)]
        """
        return [PingEndpoints(self.matched.host1.int0, self.matched.host2.int0)]

    def get_packet_assert_config(self, ping_config):
        """
        The packet assert test configuration matches the ICMP or ICMP6 echo
        requests encapsulated by Geneve solely by tcpdump BPF filter. The
        filter matches the outer carrier addresses, the Geneve VNI and the
        inner tunnelled addresses and ICMP type. grep patterns are not used
        due to tcpdump Geneve dissector issues, see
        https://github.com/LNST-project/lnst/issues/460
        """
        ip_filter = {"family": AF_INET}
        m1_carrier = self.matched.host1.eth0
        m2_carrier = self.matched.host2.eth0
        m1_carrier_ip = m1_carrier.ips_filter(**ip_filter)[0]
        m2_carrier_ip = m2_carrier.ips_filter(**ip_filter)[0]

        ip1 = ping_config.client_bind
        ip2 = ping_config.destination_address

        outer_filter = f"ip src {m1_carrier_ip} and ip dst {m2_carrier_ip}"

        if isinstance(ip2, Ip4Address):
            inner_filter = (
                f"ip src {ip1} and ip dst {ip2} and icmp[icmptype] = icmp-echo"
            )
        elif isinstance(ip2, Ip6Address):
            inner_filter = (
                f"ip6 src {ip1} and ip6 dst {ip2} and icmp6[icmp6type] = icmp6-echo"
            )
        else:
            raise Exception("The destination address is nor IPv4 or IPv6 address")

        pa_kwargs = {
            "p_filter": f"{outer_filter} and geneve {GENEVE_VNI} and {inner_filter}"
        }

        if ping_config.count:
            pa_kwargs["p_min"] = ping_config.count
        m2 = ping_config.destination
        pa_config = PacketAssertConf(m2, m2_carrier, **pa_kwargs)

        return pa_config

    @property
    def offload_nics(self):
        return [self.matched.host1.eth0, self.matched.host2.eth0]

    @property
    def pause_frames_dev_list(self):
        return [self.matched.host1.eth0, self.matched.host2.eth0]
