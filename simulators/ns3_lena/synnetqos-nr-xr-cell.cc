// Copyright (c) 2026 SynNetQoS authors
//
// SPDX-License-Identifier: GPL-2.0-only
//
// Video traffic of extended reality users in NR cells.
//
// One gNB, or up to three at the corners of a triangle, serve the same number of users each. Every
// user receives video frames with the size and jitter of 3GPP TR 38.838 over RLC unacknowledged mode.
// The radio link does not depend on the reordering timer, as nothing above HARQ returns to the gNB.
// The program writes the packets, the RLC units and the drops of the gNB:
//   packets.csv   user, rnti, cell, packet, frame, bytes, sent_ns, received_ns (-1 if never received)
//   units.csv     rnti, cell, kind (sent or received), time_ns, bytes, sent_ns, lcid
//   drops.csv     user, packet
#include "ns3/antenna-module.h"
#include "ns3/applications-module.h"
#include "ns3/core-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/nr-module.h"
#include "ns3/point-to-point-module.h"

#include <cmath>
#include <fstream>
#include <map>
#include <vector>

using namespace ns3;

namespace
{

constexpr uint32_t PACKET_BYTES = 1400;

struct PacketRow
{
    uint32_t frame;
    uint32_t bytes;
    int64_t sentNs;
    int64_t receivedNs;
};

// All packets of one user in the order in which they were sent.
struct User
{
    Ptr<Socket> sender;
    Ipv4Address address;
    std::vector<PacketRow> packets;
};

std::vector<User> users;
std::map<uint64_t, std::pair<uint32_t, uint32_t>> packetOfUid;
std::ofstream unitFile;
std::ofstream dropFile;

void
SendFrame(uint32_t user, uint32_t frame, uint32_t bytes, uint16_t port)
{
    auto& record = users[user];
    for (uint32_t left = bytes; left > 0;)
    {
        const uint32_t size = std::min(left, PACKET_BYTES);
        left -= size;
        const uint32_t count = record.packets.size();
        uint8_t content[PACKET_BYTES] = {};
        for (int byte = 0; byte < 4; ++byte)
        {
            content[byte] = count >> (8 * byte);
        }
        Ptr<Packet> packet = Create<Packet>(content, std::max(size, 4U));
        packetOfUid[packet->GetUid()] = {user, count};
        record.packets.push_back({frame, std::max(size, 4U), Simulator::Now().GetNanoSeconds(), -1});
        record.sender->SendTo(packet, 0, InetSocketAddress(record.address, port));
    }
}

void
ReceivePackets(uint32_t user, Ptr<Socket> socket)
{
    while (Ptr<Packet> packet = socket->Recv())
    {
        uint8_t content[4];
        packet->CopyData(content, 4);
        const uint32_t count = content[0] | content[1] << 8 | content[2] << 16 | content[3] << 24;
        users[user].packets.at(count).receivedNs = Simulator::Now().GetNanoSeconds();
    }
}

void
UnitSent(uint16_t cell, uint16_t rnti, uint8_t lcid, uint32_t bytes)
{
    const int64_t now = Simulator::Now().GetNanoSeconds();
    unitFile << rnti << ',' << cell << ",sent," << now << ',' << bytes << ',' << now << ',' << +lcid << '\n';
}

void
UnitReceived(uint16_t cell, uint16_t rnti, uint8_t lcid, uint32_t bytes, uint64_t delayNs)
{
    const int64_t now = Simulator::Now().GetNanoSeconds();
    unitFile << rnti << ',' << cell << ",received," << now << ',' << bytes << ',' << now - int64_t(delayNs) << ','
             << +lcid << '\n';
}

void
PacketDropped(Ptr<const Packet> packet)
{
    const auto found = packetOfUid.find(packet->GetUid());
    if (found != packetOfUid.end())
    {
        dropFile << found->second.first << ',' << found->second.second << '\n';
    }
}

// Connect the traces of every data bearer once the users are attached.
void
ConnectUnits(NetDeviceContainer gnbDevices, NetDeviceContainer ueDevices)
{
    for (uint32_t i = 0; i < gnbDevices.GetN(); ++i)
    {
        const auto device = DynamicCast<NrGnbNetDevice>(gnbDevices.Get(i));
        const std::string path = "/NodeList/" + std::to_string(device->GetNode()->GetId()) +
                                 "/DeviceList/*/NrGnbRrc/UeMap/*/DataRadioBearerMap/*/NrRlc/";
        Config::ConnectWithoutContextFailSafe(path + "TxPDU", MakeBoundCallback(&UnitSent, device->GetCellId()));
        Config::ConnectWithoutContextFailSafe(path + "TxDrop", MakeCallback(&PacketDropped));
    }
    for (uint32_t i = 0; i < ueDevices.GetN(); ++i)
    {
        const auto device = DynamicCast<NrUeNetDevice>(ueDevices.Get(i));
        const std::string path = "/NodeList/" + std::to_string(device->GetNode()->GetId()) +
                                 "/DeviceList/*/NrUeRrc/DataRadioBearerMap/*/NrRlc/";
        Config::ConnectWithoutContextFailSafe(path + "RxPDU",
                                              MakeBoundCallback(&UnitReceived, device->GetRrc()->GetCellId()));
    }
}

} // namespace

int
main(int argc, char* argv[])
{
    uint32_t cells = 1;
    uint32_t usersPerCell = 2;
    double seconds = 10;
    double timerMs = 100;
    bool outOfOrder = false;
    double siteDistance = 200;
    double bandwidthMhz = 100;
    double rateMbps = 30;
    double budgetMs = 10;
    double txPowerDbm = 44;
    double speedKmh = 3;
    uint32_t run = 1;
    std::string folder = ".";
    CommandLine cmd;
    cmd.AddValue("cells", "number of cells, 1 to 3", cells);
    cmd.AddValue("users", "users per cell", usersPerCell);
    cmd.AddValue("seconds", "length of the video traffic", seconds);
    cmd.AddValue("timer", "reordering timer in ms", timerMs);
    cmd.AddValue("outOfOrder", "switch on delivery out of order in the RLC class", outOfOrder);
    cmd.AddValue("distance", "distance between the sites in m", siteDistance);
    cmd.AddValue("bandwidth", "bandwidth in MHz", bandwidthMhz);
    cmd.AddValue("rate", "video rate in Mbit/s", rateMbps);
    cmd.AddValue("budget", "delay budget in ms, after which the gNB drops packets", budgetMs);
    cmd.AddValue("power", "transmit power of a gNB in dBm", txPowerDbm);
    cmd.AddValue("speed", "speed of the users in km/h", speedKmh);
    cmd.AddValue("run", "run number of the random generator", run);
    cmd.AddValue("folder", "output folder", folder);
    cmd.Parse(argc, argv);
    SeedManager::SetRun(run);

    Config::SetDefault("ns3::NrRlcUm::MaxTxBufferSize", UintegerValue(999999999));
    Config::SetDefault("ns3::NrRlcUm::DiscardTimerMs", UintegerValue(uint32_t(budgetMs)));
    Config::SetDefault("ns3::NrRlcUm::ReorderingTimer", TimeValue(MicroSeconds(int64_t(std::lround(timerMs * 1000)))));
    Config::SetDefault("ns3::NrRlcUm::OutOfOrderDelivery", BooleanValue(outOfOrder));
    Config::SetDefault("ns3::NrGnbRrc::QosFlowToRlcMapping", EnumValue(NrGnbRrc::RLC_UM_ALWAYS));

    NS_ABORT_MSG_IF(cells < 1 || cells > 3, "One to three cells");
    const uint32_t count = cells * usersPerCell;
    NodeContainer gnbNodes(cells);
    NodeContainer ueNodes(count);
    const std::vector<Vector> sites = {{0, 0, 10},
                                       {siteDistance, 0, 10},
                                       {siteDistance / 2, siteDistance * std::sqrt(3.0) / 2, 10}};
    MobilityHelper mobility;
    auto positions = CreateObject<ListPositionAllocator>();
    for (uint32_t i = 0; i < cells; ++i)
    {
        positions->Add(sites[i]);
    }
    mobility.SetPositionAllocator(positions);
    mobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    mobility.Install(gnbNodes);
    mobility.SetMobilityModel("ns3::ConstantVelocityMobilityModel");
    mobility.Install(ueNodes);
    auto draw = CreateObject<UniformRandomVariable>();
    draw->SetStream(1000);
    for (uint32_t i = 0; i < count; ++i)
    {
        // Uniform on a disc around the serving site, at least 10 m away.
        const Vector site = sites[i % cells];
        const double radius = siteDistance / std::sqrt(3.0);
        const double r = std::sqrt(draw->GetValue(100.0, radius * radius));
        const double angle = draw->GetValue(0, 2 * M_PI);
        const double heading = draw->GetValue(0, 2 * M_PI);
        auto model = ueNodes.Get(i)->GetObject<ConstantVelocityMobilityModel>();
        model->SetPosition({site.x + r * std::cos(angle), site.y + r * std::sin(angle), 1.5});
        model->SetVelocity({speedKmh / 3.6 * std::cos(heading), speedKmh / 3.6 * std::sin(heading), 0});
    }

    auto epcHelper = CreateObject<NrPointToPointEpcHelper>();
    auto beamforming = CreateObject<IdealBeamformingHelper>();
    beamforming->SetAttribute("BeamformingMethod", TypeIdValue(DirectPathBeamforming::GetTypeId()));
    auto nrHelper = CreateObject<NrHelper>();
    nrHelper->SetEpcHelper(epcHelper);
    nrHelper->SetBeamformingHelper(beamforming);
    epcHelper->SetAttribute("S1uLinkDelay", TimeValue(MilliSeconds(0)));

    auto channelHelper = CreateObject<NrChannelHelper>();
    channelHelper->ConfigureFactories("UMi", "Default", "ThreeGpp");
    channelHelper->SetChannelConditionModelAttribute("UpdatePeriod", TimeValue(MilliSeconds(0)));
    Config::SetDefault("ns3::ThreeGppChannelModel::UpdatePeriod", TimeValue(MilliSeconds(0)));
    channelHelper->SetPathlossAttribute("ShadowingEnabled", BooleanValue(true));
    CcBwpCreator creator;
    CcBwpCreator::SimpleOperationBandConf bandConf(3.5e9, bandwidthMhz * 1e6, 1);
    OperationBandInfo band = creator.CreateOperationBandContiguousCc(bandConf);
    channelHelper->AssignChannelsToBands({band});
    auto parts = CcBwpCreator::GetAllBwps({band});

    nrHelper->SetGnbPhyAttribute("Numerology", UintegerValue(1));
    nrHelper->SetGnbPhyAttribute("TxPower", DoubleValue(txPowerDbm));
    nrHelper->SetGnbPhyAttribute("Pattern", StringValue("DL|DL|DL|S|UL|"));
    nrHelper->SetGnbPhyAttribute("NoiseFigure", DoubleValue(5));
    nrHelper->SetUePhyAttribute("NoiseFigure", DoubleValue(9));
    nrHelper->SetSchedulerTypeId(TypeId::LookupByName("ns3::NrMacSchedulerOfdmaPF"));
    nrHelper->SetDlErrorModel("ns3::NrEesmIrT2");
    nrHelper->SetUlErrorModel("ns3::NrEesmIrT2");
    nrHelper->SetGnbDlAmcAttribute("AmcModel", EnumValue(NrAmc::ErrorModel));
    nrHelper->SetGnbAntennaAttribute("NumRows", UintegerValue(4));
    nrHelper->SetGnbAntennaAttribute("NumColumns", UintegerValue(8));
    nrHelper->SetGnbAntennaAttribute("AntennaElement", PointerValue(CreateObject<IsotropicAntennaModel>()));
    nrHelper->SetUeAntennaAttribute("NumRows", UintegerValue(1));
    nrHelper->SetUeAntennaAttribute("NumColumns", UintegerValue(2));
    nrHelper->SetUeAntennaAttribute("AntennaElement", PointerValue(CreateObject<IsotropicAntennaModel>()));

    NetDeviceContainer gnbDevices = nrHelper->InstallGnbDevice(gnbNodes, parts);
    NetDeviceContainer ueDevices = nrHelper->InstallUeDevice(ueNodes, parts);
    nrHelper->AssignStreams({.gnbDevs = gnbDevices, .ueDevs = ueDevices});

    auto [remoteHost, remoteAddress] = epcHelper->SetupRemoteHost("100Gb/s", 2500, Seconds(0));
    InternetStackHelper internet;
    internet.Install(ueNodes);
    Ipv4InterfaceContainer addresses = epcHelper->AssignUeIpv4Address(ueDevices);
    for (uint32_t i = 0; i < count; ++i)
    {
        nrHelper->AttachToGnb(ueDevices.Get(i), gnbDevices.Get(i % cells));
    }

    const uint16_t port = 5000;
    const Time start = MilliSeconds(400);
    const double interval = 1.0 / 60;
    const double meanBytes = rateMbps * 1e6 / 8 * interval;
    auto size = CreateObject<NormalRandomVariable>();
    size->SetStream(2000);
    auto jitter = CreateObject<NormalRandomVariable>();
    jitter->SetStream(2001);
    const auto truncated = [](Ptr<NormalRandomVariable> variable, double mean, double deviation, double low, double high) {
        double value = 0;
        do
        {
            value = variable->GetValue(mean, deviation * deviation);
        } while (value < low || value > high);
        return value;
    };
    users.resize(count);
    for (uint32_t i = 0; i < count; ++i)
    {
        users[i].address = addresses.GetAddress(i);
        users[i].sender = Socket::CreateSocket(remoteHost, UdpSocketFactory::GetTypeId());
        users[i].sender->Bind();
        auto receiver = Socket::CreateSocket(ueNodes.Get(i), UdpSocketFactory::GetTypeId());
        receiver->SetAttribute("RcvBufSize", UintegerValue(100000000));
        receiver->Bind(InetSocketAddress(Ipv4Address::GetAny(), port));
        receiver->SetRecvCallback(MakeBoundCallback(&ReceivePackets, i));

        NrQosFlow flow(NrQosFlow::NGBR_LOW_LAT_EMBB);
        auto rule = Create<NrQosRule>();
        NrQosRule::PacketFilter filter;
        filter.localPortStart = port;
        filter.localPortEnd = port;
        rule->Add(filter);
        nrHelper->ActivateDedicatedQosFlow(ueDevices.Get(i), flow, rule);

        const double phase = draw->GetValue(0, interval);
        for (uint32_t frame = 0; frame * interval < seconds; ++frame)
        {
            const double bytes = truncated(size, meanBytes, 0.105 * meanBytes, 0.5 * meanBytes, 1.5 * meanBytes);
            const double late = truncated(jitter, 0, 0.002, -0.004, 0.004);
            Simulator::Schedule(start + Seconds(0.004 + phase + frame * interval + late),
                                &SendFrame,
                                i,
                                frame,
                                uint32_t(bytes),
                                port);
        }
    }

    unitFile.open(folder + "/units.csv");
    unitFile << "rnti,cell,kind,time_ns,bytes,sent_ns,lcid\n";
    dropFile.open(folder + "/drops.csv");
    dropFile << "user,packet\n";
    Simulator::Schedule(start - MilliSeconds(1), &ConnectUnits, gnbDevices, ueDevices);
    Simulator::Stop(start + Seconds(seconds + 0.5));
    Simulator::Run();

    std::ofstream packetFile(folder + "/packets.csv");
    packetFile << "user,rnti,cell,packet,frame,bytes,sent_ns,received_ns\n";
    for (uint32_t i = 0; i < count; ++i)
    {
        const auto rrc = DynamicCast<NrUeNetDevice>(ueDevices.Get(i))->GetRrc();
        for (uint32_t k = 0; k < users[i].packets.size(); ++k)
        {
            const auto& packet = users[i].packets[k];
            packetFile << i << ',' << rrc->GetRnti() << ',' << rrc->GetCellId() << ',' << k << ',' << packet.frame << ','
                       << packet.bytes << ',' << packet.sentNs << ',' << packet.receivedNs << '\n';
        }
    }
    users.clear();
    Simulator::Destroy();
    return 0;
}
