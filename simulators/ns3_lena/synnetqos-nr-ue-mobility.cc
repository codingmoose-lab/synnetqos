// Copyright (c) 2022 Centre Tecnologic de Telecomunicacions de Catalunya (CTTC)
//
// SPDX-License-Identifier: GPL-2.0-only

/**
 * @ingroup examples
 * @file synnetqos-nr-ue-mobility.cc
 * @brief Downlink NR application reception and UE motion measurements.
 *
 * One gNB serves UEs with low-latency eMBB and conversational voice QoS flows.
 * The experiment records UE position, DCI, bearer PDU events and UDP reception.
 */

#include "ns3/antenna-module.h"
#include "ns3/applications-module.h"
#include "ns3/buildings-module.h"
#include "ns3/config-store-module.h"
#include "ns3/core-module.h"
#include "ns3/flow-monitor-module.h"
#include "ns3/internet-apps-module.h"
#include "ns3/internet-module.h"
#include "ns3/mobility-module.h"
#include "ns3/nr-module.h"
#include "ns3/point-to-point-module.h"

using namespace ns3;

#include <algorithm>
#include <cmath>
#include <fstream>
#include <iomanip>
#include <string>

static std::ofstream synnetqosUdpEvents;

static void
SynnetqosWriteUdpEvent(const char* eventType,
                       Ptr<const Packet> packet,
                       const Address& source,
                       const Address& destination)
{
    NS_ABORT_MSG_IF(!InetSocketAddress::IsMatchingType(source) ||
                        !InetSocketAddress::IsMatchingType(destination),
                    "UDP application trace requires IPv4 socket addresses");
    NS_ABORT_MSG_IF(packet->GetSize() < 12, "UDP application packet lacks sequence/time header");
    SeqTsHeader header;
    NS_ABORT_MSG_IF(packet->PeekHeader(header) != 12,
                    "Cannot read UDP application sequence/time header");
    auto from = InetSocketAddress::ConvertFrom(source);
    auto to = InetSocketAddress::ConvertFrom(destination);
    synnetqosUdpEvents << eventType << ',' << Simulator::Now().GetNanoSeconds()
                        << ',' << from.GetIpv4() << ',' << from.GetPort()
                        << ',' << to.GetIpv4() << ',' << to.GetPort()
                        << ',' << header.GetSeq() << ',' << packet->GetSize()
                        << ',' << header.GetTs().GetNanoSeconds() << '\n';
}

static void
SynnetqosWriteUdpRx(Ipv4Address ueAddress,
                    uint16_t destinationPort,
                    Ptr<const Packet> packet,
                    const Address& source,
                    const Address& destination)
{
    SynnetqosWriteUdpEvent("RX", packet, source,
                           InetSocketAddress(ueAddress, destinationPort));
}

static void
SynnetqosWriteUdpTx(Ptr<const Packet> packet,
                    const Address& source,
                    const Address& destination)
{
    SynnetqosWriteUdpEvent("TX", packet, source, destination);
}

static std::ofstream synnetqosDciStream;
static uint32_t synnetqosRbTotal = 0;
static uint32_t synnetqosRbPerRbg = 0;

static void
SynnetqosRecordDlDci(const SfnSf sfn,
                     const uint16_t cellId,
                     const uint16_t ignoredRnti,
                     const uint8_t bwpId,
                     Ptr<const NrControlMessage> message)
{
    if (message->GetMessageType() != NrControlMessage::DL_DCI)
    {
        return;
    }
    Ptr<const NrDlDciMessage> readOnlyDci = DynamicCast<const NrDlDciMessage>(message);
    NS_ABORT_MSG_IF(!readOnlyDci, "Unable to read the downlink DCI message");
    // This release has a non-const DCI getter. The callback reads without modifying it.
    Ptr<NrDlDciMessage> dlDci = ConstCast<NrDlDciMessage>(readOnlyDci);
    auto dci = dlDci->GetDciInfoElement();
    if (!dci || dci->m_type != DciInfoElementTdma::DATA ||
        dci->m_format != DciInfoElementTdma::DL)
    {
        return;
    }
    const auto& mask = dci->m_rbgBitmask;
    NS_ABORT_MSG_IF(synnetqosRbPerRbg == 0 || synnetqosRbTotal == 0,
                    "Missing BWP resource dimensions");
    NS_ABORT_MSG_IF(mask.size() * synnetqosRbPerRbg != synnetqosRbTotal,
                    "RBG bitmask width does not match this BWP");
    std::string bits;
    bits.reserve(mask.size());
    uint32_t selected = 0;
    for (bool assigned : mask)
    {
        bits.push_back(assigned ? '1' : '0');
        selected += assigned ? 1 : 0;
    }
    NS_ABORT_MSG_IF(selected == 0, "Data DCI without assigned RBG");
    SfnSf dataSlot = sfn;
    dataSlot.Add(dlDci->GetKDelay());
    uint32_t prbSymbols = selected * synnetqosRbPerRbg * dci->m_numSym;
    double fraction = static_cast<double>(prbSymbols) /
                      static_cast<double>(synnetqosRbTotal * 14);
    synnetqosDciStream << std::setprecision(12) << Simulator::Now().GetSeconds()
                      << ',' << cellId << ',' << +bwpId << ',' << dci->m_rnti
                      << ',' << dataSlot.GetFrame() << ',' << +dataSlot.GetSubframe()
                      << ',' << +dataSlot.GetSlot() << ',' << +dci->m_symStart
                      << ',' << +dci->m_numSym << ',' << +dci->m_harqProcess
                      << ',' << +dci->m_ndi << ',' << +dci->m_rv
                      << ',' << +dci->m_mcs << ',' << dci->m_tbSize
                      << ',' << bits << ',' << selected << ',' << mask.size()
                      << ',' << synnetqosRbPerRbg << ',' << synnetqosRbTotal
                      << ',' << prbSymbols << ',' << fraction << '\n';
}


static void
SynnetqosRecordUeIpRnti(NetDeviceContainer lowDevices,
                         Ipv4InterfaceContainer lowAddresses,
                         NetDeviceContainer voiceDevices,
                         Ipv4InterfaceContainer voiceAddresses,
                         std::string filename)
{
    std::ofstream output(filename, std::ios::out);
    NS_ABORT_MSG_IF(!output.is_open(), "Cannot create UE address and RNTI table");
    output << "ipv4,RNTI,destination_port\n";
    for (uint32_t i = 0; i < lowDevices.GetN(); ++i)
    {
        Ptr<NrUeNetDevice> device = DynamicCast<NrUeNetDevice>(lowDevices.Get(i));
        NS_ABORT_MSG_IF(!device || !device->GetRrc(), "Missing low-latency UE RRC");
        uint16_t rnti = device->GetRrc()->GetRnti();
        NS_ABORT_MSG_IF(!rnti, "Unassigned low-latency UE RNTI");
        output << lowAddresses.GetAddress(i) << ',' << rnti << ",1234\n";
    }
    for (uint32_t i = 0; i < voiceDevices.GetN(); ++i)
    {
        Ptr<NrUeNetDevice> device = DynamicCast<NrUeNetDevice>(voiceDevices.Get(i));
        NS_ABORT_MSG_IF(!device || !device->GetRrc(), "Missing voice UE RRC");
        uint16_t rnti = device->GetRrc()->GetRnti();
        NS_ABORT_MSG_IF(!rnti, "Unassigned voice UE RNTI");
        output << voiceAddresses.GetAddress(i) << ',' << rnti << ",1235\n";
    }
}

static void
SynnetqosRecordRadioGeometry(NetDeviceContainer gnbDevices,
                              NetDeviceContainer lowDevices,
                              Ipv4InterfaceContainer lowAddresses,
                              NetDeviceContainer voiceDevices,
                              Ipv4InterfaceContainer voiceAddresses,
                              std::string filename)
{
    NS_ABORT_MSG_IF(gnbDevices.GetN() != 1, "A single gNB is required");
    Ptr<MobilityModel> station = gnbDevices.Get(0)->GetNode()->GetObject<MobilityModel>();
    NS_ABORT_MSG_IF(!station, "Missing gNB mobility model");
    Vector gnb = station->GetPosition();
    std::ofstream output(filename, std::ios::out);
    NS_ABORT_MSG_IF(!output.is_open(), "Cannot create radio geometry table");
    output << std::setprecision(15);
    output << "ipv4,RNTI,destination_port,ue_x_m,ue_y_m,ue_z_m,"
              "gnb_x_m,gnb_y_m,gnb_z_m,horizontal_distance_m,distance_3d_m\n";
    auto writeUes = [&](NetDeviceContainer devices, Ipv4InterfaceContainer addresses,
                        uint16_t destinationPort) {
        NS_ABORT_MSG_IF(devices.GetN() != addresses.GetN(), "UE address count mismatch");
        for (uint32_t i = 0; i < devices.GetN(); ++i)
        {
            Ptr<NrUeNetDevice> dev = DynamicCast<NrUeNetDevice>(devices.Get(i));
            NS_ABORT_MSG_IF(!dev || !dev->GetRrc(), "Missing UE RRC");
            Ptr<MobilityModel> mobility = dev->GetNode()->GetObject<MobilityModel>();
            NS_ABORT_MSG_IF(!mobility, "Missing UE mobility model");
            Vector ue = mobility->GetPosition();
            double horizontal = std::hypot(ue.x - gnb.x, ue.y - gnb.y);
            double distance = std::hypot(horizontal, ue.z - gnb.z);
            output << addresses.GetAddress(i) << ',' << dev->GetRrc()->GetRnti() << ','
                   << destinationPort << ',' << ue.x << ',' << ue.y << ',' << ue.z << ','
                   << gnb.x << ',' << gnb.y << ',' << gnb.z << ','
                   << horizontal << ',' << distance << '\n';
        }
    };
    writeUes(lowDevices, lowAddresses, 1234);
    writeUes(voiceDevices, voiceAddresses, 1235);
}

static void
SynnetqosRecordUdpFlowSnapshot(Ptr<FlowMonitor> monitor,
                               Ptr<Ipv4FlowClassifier> classifier,
                               std::string filename)
{
    std::ofstream output(filename, std::ios::out | std::ios::app);
    NS_ABORT_MSG_IF(!output.is_open(), "Cannot append UDP flow snapshot");
    output << std::setprecision(15);
    for (const auto& item : monitor->GetFlowStats())
    {
        Ipv4FlowClassifier::FiveTuple identity = classifier->FindFlow(item.first);
        if (identity.protocol != 17)
        {
            continue;
        }
        const auto& count = item.second;
        output << Simulator::Now().GetSeconds() << ','
               << identity.sourceAddress << ':' << identity.sourcePort << ','
               << identity.destinationAddress << ':' << identity.destinationPort << ','
               << count.txPackets << ',' << count.rxPackets << ','
               << count.txBytes << ',' << count.rxBytes << ','
               << count.delaySum.GetSeconds() << ',' << count.jitterSum.GetSeconds() << '\n';
    }
}

static std::ofstream synnetqosPositionStream;

static void
SynnetqosRecordUePositions(NetDeviceContainer gnbDevices,
                            NetDeviceContainer lowDevices,
                            Ipv4InterfaceContainer lowAddresses,
                            NetDeviceContainer voiceDevices,
                            Ipv4InterfaceContainer voiceAddresses)
{
    Ptr<MobilityModel> gnb = gnbDevices.Get(0)->GetNode()->GetObject<MobilityModel>();
    NS_ABORT_MSG_IF(!gnb, "Missing gNB position source");
    Vector station = gnb->GetPosition();
    auto writeGroup = [&](NetDeviceContainer devices, Ipv4InterfaceContainer addresses) {
        for (uint32_t i = 0; i < devices.GetN(); ++i)
        {
            Ptr<NrUeNetDevice> device = DynamicCast<NrUeNetDevice>(devices.Get(i));
            NS_ABORT_MSG_IF(!device || !device->GetRrc(), "Missing UE radio identifier");
            Ptr<MobilityModel> mobility = device->GetNode()->GetObject<MobilityModel>();
            NS_ABORT_MSG_IF(!mobility, "Missing UE position source");
            Vector position = mobility->GetPosition();
            Vector speed = mobility->GetVelocity();
            double distance = std::hypot(std::hypot(position.x - station.x,
                                                    position.y - station.y),
                                         position.z - station.z);
            synnetqosPositionStream << std::setprecision(15)
                                   << Simulator::Now().GetNanoSeconds()
                                   << ',' << addresses.GetAddress(i)
                                   << ',' << device->GetRrc()->GetRnti()
                                   << ',' << position.x << ',' << position.y << ',' << position.z
                                   << ',' << speed.x << ',' << speed.y << ',' << speed.z
                                   << ',' << distance << '\n';
        }
    };
    writeGroup(lowDevices, lowAddresses);
    writeGroup(voiceDevices, voiceAddresses);
}

NS_LOG_COMPONENT_DEFINE("CttcNrSimpleQosSched");

int
main(int argc, char* argv[])
{
    /*
     * Variables that represent the parameters we will accept as input by the
     * command line. Each of them is initialized with a default value, and
     * possibly overridden below when command-line arguments are parsed.
     */
    // Scenario parameters (that we will use inside this script):
    uint16_t gNbNum = 1;
    uint16_t ueNumPergNb = 2;
    bool logging = false;

    // Simulation parameters. Please don't use double to indicate seconds; use
    // ns-3 Time values which use integers to avoid portability issues.
    Time simTime = MilliSeconds(5000);
    Time udpAppStartTime = MilliSeconds(400);

    // NR parameters. We will take the input from the command line, and then we
    // will pass them inside the NR module.
    uint16_t numerology = 0;
    double centralFrequency = 4e9;
    double bandwidth = 5e6;
    double totalTxPower = 43;
    double synnetqosUeAreaSideM = 100.0;
    double synnetqosGnbHeightM = 10.0;
    double synnetqosUeSpeedMps = 0.0;
    double synnetqosMotionStartS = 1.0;
    double synnetqosMotionEndS = 3.8;
    bool synnetqosShadowingEnabled = false;

    bool enableOfdma = false;

    uint8_t priorityTrafficScenario = 0; // default is saturation

    uint16_t mcsTable = 2;

    // Where we will store the output files.
    std::string simTag = "default";
    std::string outputDir = "./";

    /*
     * From here, we instruct the ns3::CommandLine class of all the input parameters
     * that we may accept as input, as well as their description, and the storage
     * variable.
     */
    uint32_t synnetqosRunIndex = 1;
    uint32_t synnetqosExtraVoicePacketSize = 0;
    uint32_t synnetqosExtraVoiceIntervalUs = 500;
    double synnetqosTrafficChangeStart = 1.0;
    CommandLine cmd;

    cmd.AddValue("gNbNum", "The number of gNbs in multiple-ue topology", gNbNum);
    cmd.AddValue("ueNumPergNb", "The number of UE per gNb in multiple-ue topology", ueNumPergNb);
    cmd.AddValue("logging", "Enable logging", logging);
    cmd.AddValue("priorityTrafficScenario",
                 "The traffic scenario for the case of priority. Can be 0: saturation"
                 "or 1: medium-load",
                 priorityTrafficScenario);
    cmd.AddValue("simTime", "Simulation time", simTime);
    cmd.AddValue("numerology", "The numerology to be used", numerology);
    cmd.AddValue("centralFrequency", "The system frequency to be used", centralFrequency);
    cmd.AddValue("bandwidth", "The system bandwidth to be used", bandwidth);
    cmd.AddValue("totalTxPower",
                 "total tx power that will be proportionally assigned to"
                 " bands, CCs and bandwidth parts depending on each BWP bandwidth ",
                 totalTxPower);
    cmd.AddValue("simTag",
                 "tag to be appended to output filenames to distinguish simulation campaigns",
                 simTag);
    cmd.AddValue("outputDir", "directory where to store simulation results", outputDir);
    cmd.AddValue("enableOfdma",
                 "If set to true it enables Ofdma scheduler. Default value is false (Tdma)",
                 enableOfdma);

    cmd.AddValue("synnetqosRunIndex", "Random stream run number", synnetqosRunIndex);
    cmd.AddValue("synnetqosExtraVoicePacketSize", "Extra UDP voice-flow packet size in bytes, zero disables", synnetqosExtraVoicePacketSize);
    cmd.AddValue("synnetqosExtraVoiceIntervalUs", "Extra voice UDP packet interval in microseconds", synnetqosExtraVoiceIntervalUs);
    cmd.AddValue("synnetqosTrafficChangeStart", "Extra UDP voice-flow starting time in seconds", synnetqosTrafficChangeStart);
    cmd.AddValue("synnetqosUeAreaSideM", "Square UE placement area side length in metres", synnetqosUeAreaSideM);
    cmd.AddValue("synnetqosGnbHeightM", "gNB height in metres", synnetqosGnbHeightM);
    cmd.AddValue("synnetqosShadowingEnabled", "Enable the 3GPP path-loss shadowing model", synnetqosShadowingEnabled);
    cmd.AddValue("synnetqosUeSpeedMps", "UE horizontal outward speed in metres per second", synnetqosUeSpeedMps);
    cmd.AddValue("synnetqosMotionStartS", "UE motion start in seconds", synnetqosMotionStartS);
    cmd.AddValue("synnetqosMotionEndS", "UE motion stop in seconds", synnetqosMotionEndS);
    cmd.Parse(argc, argv);
    NS_ABORT_MSG_IF(!std::isfinite(synnetqosUeAreaSideM) ||
                        synnetqosUeAreaSideM < 3.0 || synnetqosUeAreaSideM > 400.0,
                    "UE area must be between 3 and 400 metres");
    NS_ABORT_MSG_IF(!std::isfinite(synnetqosGnbHeightM) ||
                        synnetqosGnbHeightM < 1.5 || synnetqosGnbHeightM > 30.0,
                    "gNB height must be between 1.5 and 30 metres");
    NS_ABORT_MSG_IF(!std::isfinite(synnetqosUeSpeedMps) ||
                        synnetqosUeSpeedMps < 0.0 || synnetqosUeSpeedMps > 30.0,
                    "UE speed must be between 0 and 30 metres per second");
    NS_ABORT_MSG_IF(!std::isfinite(synnetqosMotionStartS) ||
                        !std::isfinite(synnetqosMotionEndS) ||
                        synnetqosMotionStartS < 0.8 ||
                        synnetqosMotionStartS >= synnetqosMotionEndS ||
                        synnetqosMotionEndS >= simTime.GetSeconds() - 0.2 ||
                        simTime.GetSeconds() <= 1.58,
                    "UE motion interval must follow initial packet reception and precede simulation end");
    RngSeedManager::SetRun(synnetqosRunIndex);

    // enable logging or not
    if (logging)
    {
        auto logLevel1 =
            (LogLevel)(LOG_PREFIX_FUNC | LOG_PREFIX_TIME | LOG_PREFIX_NODE | LOG_LEVEL_INFO);
        LogComponentEnable("NrMacSchedulerNs3", logLevel1);
        LogComponentEnable("NrMacSchedulerTdma", logLevel1);
    }

    Config::SetDefault("ns3::NrRlcUm::MaxTxBufferSize", UintegerValue(999999999));

    /*
     * Create the scenario. In our examples, we heavily use helpers that setup
     * the gnbs and ue following a pre-defined pattern. Please have a look at the
     * GridScenarioHelper documentation to see how the nodes will be distributed.
     */
    // Install one fixed gNB and UEs with continuous, constant-velocity mobility models.
    NS_ABORT_MSG_IF(gNbNum != 1 || ueNumPergNb != 4,
                    "UE movement measurements require one gNB and four UEs");
    NodeContainer gnbNodes;
    gnbNodes.Create(gNbNum);
    NodeContainer ueNodes;
    ueNodes.Create(ueNumPergNb * gNbNum);

    Ptr<ListPositionAllocator> gnbLocations = CreateObject<ListPositionAllocator>();
    gnbLocations->Add(Vector(0.0, 0.0, synnetqosGnbHeightM));
    MobilityHelper gnbMobility;
    gnbMobility.SetPositionAllocator(gnbLocations);
    gnbMobility.SetMobilityModel("ns3::ConstantPositionMobilityModel");
    gnbMobility.Install(gnbNodes);

    Ptr<UniformRandomVariable> xRandom = CreateObject<UniformRandomVariable>();
    Ptr<UniformRandomVariable> yRandom = CreateObject<UniformRandomVariable>();
    xRandom->SetStream(17001);
    yRandom->SetStream(17002);
    Ptr<ListPositionAllocator> ueLocations = CreateObject<ListPositionAllocator>();
    for (uint32_t i = 0; i < ueNodes.GetN(); ++i)
    {
        double x = xRandom->GetValue(synnetqosUeAreaSideM * 0.15,
                                     synnetqosUeAreaSideM * 0.75);
        double y = yRandom->GetValue(synnetqosUeAreaSideM * 0.15,
                                     synnetqosUeAreaSideM * 0.75);
        ueLocations->Add(Vector(x, y, 1.5));
    }
    MobilityHelper ueMobility;
    ueMobility.SetPositionAllocator(ueLocations);
    ueMobility.SetMobilityModel("ns3::ConstantVelocityMobilityModel");
    ueMobility.Install(ueNodes);
    for (uint32_t i = 0; i < ueNodes.GetN(); ++i)
    {
        Ptr<ConstantVelocityMobilityModel> mobile =
            ueNodes.Get(i)->GetObject<ConstantVelocityMobilityModel>();
        NS_ABORT_MSG_IF(!mobile, "Missing constant-velocity UE mobility model");
        Vector location = mobile->GetPosition();
        double horizontal = std::hypot(location.x, location.y);
        NS_ABORT_MSG_IF(horizontal <= 0.0, "UE starting distance must be positive");
        Vector velocity(synnetqosUeSpeedMps * location.x / horizontal,
                        synnetqosUeSpeedMps * location.y / horizontal, 0.0);
        Simulator::Schedule(Seconds(synnetqosMotionStartS),
                            &ConstantVelocityMobilityModel::SetVelocity, mobile, velocity);
        Simulator::Schedule(Seconds(synnetqosMotionEndS),
                            &ConstantVelocityMobilityModel::SetVelocity, mobile,
                            Vector(0.0, 0.0, 0.0));
    }

    uint32_t udpPacketSizeULL;
    uint32_t udpPacketSizeBe;
    uint32_t lambdaULL = 1000;
    uint32_t lambdaBe = 1000;

    if (priorityTrafficScenario == 0) // saturation
    {
        udpPacketSizeULL = 3000;
        udpPacketSizeBe = 3000;
    }
    else if (priorityTrafficScenario == 1) // medium-load
    {
        udpPacketSizeULL = 3000;
        udpPacketSizeBe = 1252;
    }
    else
    {
        NS_ABORT_MSG("The priorityTrafficScenario chosen is not correct. "
                     "Please choose among 0: saturation and 1: medium-load");
    }

    /*
     * Create two different NodeContainer for the different traffic type.
     * In ueLowLat we will put the UEs that will receive low-latency traffic,
     * while in ueVoice we will put the UEs that will receive the voice traffic.
     */
    NodeContainer ueLowLatContainer;
    NodeContainer ueVoiceContainer;

    for (uint32_t j = 0; j < ueNodes.GetN(); ++j)
    {
        Ptr<Node> ue = ueNodes.Get(j);

        j % 2 == 0 ? ueLowLatContainer.Add(ue) : ueVoiceContainer.Add(ue);
    }

    if (priorityTrafficScenario == 1)
    {
        lambdaULL = 1000 / ueLowLatContainer.GetN();
        lambdaBe = 1000 / ueVoiceContainer.GetN();
    }

    // setup the nr simulation
    Ptr<NrPointToPointEpcHelper> nrEpcHelper = CreateObject<NrPointToPointEpcHelper>();
    Ptr<IdealBeamformingHelper> idealBeamformingHelper = CreateObject<IdealBeamformingHelper>();
    Ptr<NrHelper> nrHelper = CreateObject<NrHelper>();

    // Put the pointers inside nrHelper
    nrHelper->SetBeamformingHelper(idealBeamformingHelper);
    nrHelper->SetEpcHelper(nrEpcHelper);
    nrEpcHelper->SetAttribute("S1uLinkDelay", TimeValue(MilliSeconds(0)));

    std::stringstream schedulerType;
    std::string subType;
    std::string sched;

    subType = !enableOfdma ? "Tdma" : "Ofdma";
    sched = "Qos";
    schedulerType << "ns3::NrMacScheduler" << subType << sched;
    std::cout << "SchedulerType: " << schedulerType.str() << std::endl;
    nrHelper->SetSchedulerTypeId(TypeId::LookupByName(schedulerType.str()));

    // Error Model: gNB and UE with same spectrum error model.
    std::string errorModel = "ns3::NrEesmIrT" + std::to_string(mcsTable);
    nrHelper->SetDlErrorModel(errorModel);
    nrHelper->SetUlErrorModel(errorModel);

    // Both DL and UL AMC will have the same model behind.
    nrHelper->SetGnbDlAmcAttribute("AmcModel", EnumValue(NrAmc::ErrorModel));
    nrHelper->SetGnbUlAmcAttribute("AmcModel", EnumValue(NrAmc::ErrorModel));

    // Beamforming method
    idealBeamformingHelper->SetAttribute("BeamformingPeriodicity",
                                         TimeValue(MilliSeconds(20)));
    idealBeamformingHelper->SetAttribute("BeamformingMethod",
                                         TypeIdValue(DirectPathBeamforming::GetTypeId()));

    // Antennas for all the UEs
    nrHelper->SetUeAntennaAttribute("NumRows", UintegerValue(1));
    nrHelper->SetUeAntennaAttribute("NumColumns", UintegerValue(1));
    nrHelper->SetUeAntennaAttribute("AntennaElement",
                                    PointerValue(CreateObject<IsotropicAntennaModel>()));

    // Antennas for all the gNbs
    nrHelper->SetGnbAntennaAttribute("NumRows", UintegerValue(1));
    nrHelper->SetGnbAntennaAttribute("NumColumns", UintegerValue(1));
    nrHelper->SetGnbAntennaAttribute("AntennaElement",
                                     PointerValue(CreateObject<IsotropicAntennaModel>()));

    /*
     * Setup the configuration of the spectrum. One operation band is deployed
     * with 1 component carrier (CC), automatically generated by the ccBwpManager
     */
    BandwidthPartInfoPtrVector allBwps;
    CcBwpCreator ccBwpCreator;
    OperationBandInfo band;
    const uint8_t numOfCcs = 1;

    /*
     * The configured spectrum division for TDD is:
     *
     * |----Band1----|
     * |-----CC1-----|
     * |-----BWP1----|
     */

    // Create the configuration for the CcBwpHelper. SimpleOperationBandConf creates
    // a single BWP per CC
    CcBwpCreator::SimpleOperationBandConf bandConf(centralFrequency, bandwidth, numOfCcs);

    bandConf.m_numBwp = 1;
    // By using the configuration created, it is time to make the operation band
    band = ccBwpCreator.CreateOperationBandContiguousCc(bandConf);
    Ptr<NrChannelHelper> channelHelper = CreateObject<NrChannelHelper>();
    // Set the spectrum channel
    channelHelper->ConfigureFactories("UMi", "Default", "ThreeGpp");
    // Set attributes for the channel
    channelHelper->SetPathlossAttribute("ShadowingEnabled",
                                        BooleanValue(synnetqosShadowingEnabled));
    Config::SetDefault("ns3::ThreeGppChannelModel::UpdatePeriod", TimeValue(MilliSeconds(0)));
    channelHelper->SetChannelConditionModelAttribute("UpdatePeriod", TimeValue(MilliSeconds(0)));
    // Set and create the channel to the band
    channelHelper->AssignChannelsToBands({band});
    allBwps = CcBwpCreator::GetAllBwps({band});

    double x = pow(10, totalTxPower / 10);

    Packet::EnableChecking();
    Packet::EnablePrinting();

    uint32_t bwpIdForLowLat = 0;
    uint32_t bwpIdForVoice = 0;

    // gNb routing between flow and bandwidh part
    nrHelper->SetGnbBwpManagerAlgorithmAttribute("NGBR_LOW_LAT_EMBB",
                                                 UintegerValue(bwpIdForLowLat));
    nrHelper->SetGnbBwpManagerAlgorithmAttribute("GBR_CONV_VOICE", UintegerValue(bwpIdForVoice));

    /*
     * We have configured the attributes we needed. Now, install and get the pointers
     * to the NetDevices, which contains all the NR stack:
     */
    NetDeviceContainer gnbNetDev =
        nrHelper->InstallGnbDevice(gnbNodes, allBwps);
    NetDeviceContainer ueLowLatNetDev = nrHelper->InstallUeDevice(ueLowLatContainer, allBwps);
    NetDeviceContainer ueVoiceNetDev = nrHelper->InstallUeDevice(ueVoiceContainer, allBwps);

    NetDeviceContainer ueNetDevs;
    ueNetDevs.Add(ueLowLatNetDev);
    ueNetDevs.Add(ueVoiceNetDev);
    nrHelper->AssignStreams({.gnbDevs = gnbNetDev, .ueDevs = ueNetDevs});

    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0)->SetAttribute("Numerology", UintegerValue(numerology));
    NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0)->SetAttribute("TxPower", DoubleValue(10 * log10(x)));

    // create the internet and install the IP stack on the UEs
    // get SGW/PGW and create a single RemoteHost
    auto [remoteHost, remoteHostIpv4Address] =
        nrEpcHelper->SetupRemoteHost("100Gb/s", 2500, Seconds(0.000));

    InternetStackHelper internet;

    internet.Install(ueNodes);

    Ipv4InterfaceContainer ueLowLatIpIface;
    Ipv4InterfaceContainer ueVoiceIpIface;
    ueLowLatIpIface = nrEpcHelper->AssignUeIpv4Address(NetDeviceContainer(ueLowLatNetDev));
    ueVoiceIpIface = nrEpcHelper->AssignUeIpv4Address(NetDeviceContainer(ueVoiceNetDev));

    // attach UEs to the closest gNB
    nrHelper->AttachToClosestGnb(ueLowLatNetDev, gnbNetDev);
    nrHelper->AttachToClosestGnb(ueVoiceNetDev, gnbNetDev);

    /*
     * Traffic part. Install two kind of traffic: low-latency and voice, each
     * identified by a particular source port.
     */
    uint16_t dlPortLowLat = 1234;
    uint16_t dlPortVoice = 1235;

    ApplicationContainer serverApps;

    // The sink will always listen to the specified ports
    UdpServerHelper dlPacketSinkLowLat(dlPortLowLat);
    UdpServerHelper dlPacketSinkVoice(dlPortVoice);

    // The server, that is the application which is listening, is installed in the UE
    serverApps.Add(dlPacketSinkLowLat.Install(ueLowLatContainer));
    serverApps.Add(dlPacketSinkVoice.Install(ueVoiceContainer));

    /*
     * Configure attributes for the different generators, using user-provided
     * parameters for generating a CBR traffic
     *
     * Low-Latency configuration and object creation:
     */
    UdpClientHelper dlClientLowLat;
    dlClientLowLat.SetAttribute("MaxPackets", UintegerValue(0xFFFFFFFF));
    dlClientLowLat.SetAttribute("PacketSize", UintegerValue(udpPacketSizeULL));
    dlClientLowLat.SetAttribute("Interval", TimeValue(Seconds(1.0 / lambdaULL)));

    // The QoS flow that will carry low latency traffic
    NrQosFlow lowLatFlow(NrQosFlow::NGBR_LOW_LAT_EMBB);

    // The filter for the low-latency traffic
    Ptr<NrQosRule> lowLatRule = Create<NrQosRule>();
    NrQosRule::PacketFilter dlpfLowLat;
    dlpfLowLat.localPortStart = dlPortLowLat;
    dlpfLowLat.localPortEnd = dlPortLowLat;
    lowLatRule->Add(dlpfLowLat);

    // Voice configuration and object creation:
    UdpClientHelper dlClientVoice;
    dlClientVoice.SetAttribute("MaxPackets", UintegerValue(0xFFFFFFFF));
    dlClientVoice.SetAttribute("PacketSize", UintegerValue(udpPacketSizeBe));
    dlClientVoice.SetAttribute("Interval", TimeValue(Seconds(1.0 / lambdaBe)));

    // The QoS flow that will carry voice traffic
    NrQosFlow voiceFlow(NrQosFlow::GBR_CONV_VOICE);

    // The filter for the voice traffic
    Ptr<NrQosRule> voiceRule = Create<NrQosRule>();
    NrQosRule::PacketFilter dlpfVoice;
    dlpfVoice.localPortStart = dlPortVoice;
    dlpfVoice.localPortEnd = dlPortVoice;
    voiceRule->Add(dlpfVoice);

    //  Install the applications
    ApplicationContainer clientApps;

    for (uint32_t i = 0; i < ueLowLatContainer.GetN(); ++i)
    {
        Ptr<NetDevice> ueDevice = ueLowLatNetDev.Get(i);
        Address ueAddress = ueLowLatIpIface.GetAddress(i);

        // The client, who is transmitting, is installed in the remote host,
        // with destination address set to the address of the UE
        dlClientLowLat.SetAttribute(
            "Remote",
            AddressValue(addressUtils::ConvertToSocketAddress(ueAddress, dlPortLowLat)));
        clientApps.Add(dlClientLowLat.Install(remoteHost));

        // Activate a dedicated QoS flow for the traffic type
        nrHelper->ActivateDedicatedQosFlow(ueDevice, lowLatFlow, lowLatRule);
    }

    for (uint32_t i = 0; i < ueVoiceContainer.GetN(); ++i)
    {
        Ptr<NetDevice> ueDevice = ueVoiceNetDev.Get(i);
        Address ueAddress = ueVoiceIpIface.GetAddress(i);

        // The client, who is transmitting, is installed in the remote host,
        // with destination address set to the address of the UE
        dlClientVoice.SetAttribute(
            "Remote",
            AddressValue(addressUtils::ConvertToSocketAddress(ueAddress, dlPortVoice)));
        clientApps.Add(dlClientVoice.Install(remoteHost));

        // Activate a dedicated QoS flow for the traffic type
        nrHelper->ActivateDedicatedQosFlow(ueDevice, voiceFlow, voiceRule);
    }

    ApplicationContainer extraVoiceApps;
    if (synnetqosExtraVoicePacketSize > 0)
    {
        NS_ABORT_MSG_IF(ueVoiceContainer.GetN() == 0, "No UE with voice QoS flow");
        NS_ABORT_MSG_IF(synnetqosTrafficChangeStart <= udpAppStartTime.GetSeconds() ||
                        synnetqosTrafficChangeStart >= simTime.GetSeconds(),
                        "Extra UDP flow must start after original traffic and before simulation end");
        UdpClientHelper extraVoice;
        extraVoice.SetAttribute("MaxPackets", UintegerValue(0xFFFFFFFF));
        extraVoice.SetAttribute("PacketSize", UintegerValue(synnetqosExtraVoicePacketSize));
        NS_ABORT_MSG_IF(synnetqosExtraVoiceIntervalUs == 0, "UDP packet interval must be positive");
        extraVoice.SetAttribute("Interval", TimeValue(MicroSeconds(synnetqosExtraVoiceIntervalUs)));
        extraVoice.SetAttribute("Remote", AddressValue(addressUtils::ConvertToSocketAddress(
            ueVoiceIpIface.GetAddress(0), dlPortVoice)));
        extraVoiceApps.Add(extraVoice.Install(remoteHost));
        extraVoiceApps.Start(Seconds(synnetqosTrafficChangeStart));
        extraVoiceApps.Stop(simTime);
    }

    synnetqosUdpEvents.open(outputDir + "/NrUdpApplicationEvents.csv", std::ios::out);
    NS_ABORT_MSG_IF(!synnetqosUdpEvents.is_open(), "Cannot create UDP event trace");
    synnetqosUdpEvents << "event_type,event_time_ns,source_ipv4,source_port,"
                          "destination_ipv4,destination_port,sequence_number,"
                          "packet_size_bytes,header_send_time_ns\n";
    NS_ABORT_MSG_IF(serverApps.GetN() != ueLowLatContainer.GetN() + ueVoiceContainer.GetN(),
                    "UDP receiver and UE identity counts differ");
    for (uint32_t i = 0; i < ueLowLatContainer.GetN(); ++i)
    {
        bool connected = serverApps.Get(i)->TraceConnectWithoutContext(
            "RxWithAddresses",
            MakeBoundCallback(&SynnetqosWriteUdpRx, ueLowLatIpIface.GetAddress(i),
                              dlPortLowLat));
        NS_ABORT_MSG_IF(!connected, "Missing low-latency UDP receiver trace");
    }
    for (uint32_t i = 0; i < ueVoiceContainer.GetN(); ++i)
    {
        bool connected = serverApps.Get(i + ueLowLatContainer.GetN())->TraceConnectWithoutContext(
            "RxWithAddresses",
            MakeBoundCallback(&SynnetqosWriteUdpRx, ueVoiceIpIface.GetAddress(i),
                              dlPortVoice));
        NS_ABORT_MSG_IF(!connected, "Missing voice UDP receiver trace");
    }
    for (uint32_t i = 0; i < clientApps.GetN(); ++i)
    {
        bool connected = clientApps.Get(i)->TraceConnectWithoutContext(
            "TxWithAddresses", MakeCallback(&SynnetqosWriteUdpTx));
        NS_ABORT_MSG_IF(!connected, "Missing UDP client transmitter trace");
    }
    for (uint32_t i = 0; i < extraVoiceApps.GetN(); ++i)
    {
        bool connected = extraVoiceApps.Get(i)->TraceConnectWithoutContext(
            "TxWithAddresses", MakeCallback(&SynnetqosWriteUdpTx));
        NS_ABORT_MSG_IF(!connected, "Missing extra UDP client transmitter trace");
    }

    // start UDP server and client apps
    serverApps.Start(udpAppStartTime);
    clientApps.Start(udpAppStartTime);
    serverApps.Stop(simTime);
    clientApps.Stop(simTime);

    // enable the traces provided by the nr module
    // nrHelper->EnableTraces();

    Config::SetDefault("ns3::NrMacSchedulingStats::DlOutputFilename",
                       StringValue(outputDir + "/NrDlMacStats.txt"));
    // Record downlink RLC and PDCP PDU transmissions and receptions for each run.
    Config::SetDefault("ns3::NrBearerStatsSimple::DlRlcTxOutputFilename",
                       StringValue(outputDir + "/NrDlTxRlcStats.txt"));
    Config::SetDefault("ns3::NrBearerStatsSimple::DlRlcRxOutputFilename",
                       StringValue(outputDir + "/NrDlRxRlcStats.txt"));
    Config::SetDefault("ns3::NrBearerStatsSimple::DlPdcpTxOutputFilename",
                       StringValue(outputDir + "/NrDlPdcpTxStats.txt"));
    Config::SetDefault("ns3::NrBearerStatsSimple::DlPdcpRxOutputFilename",
                       StringValue(outputDir + "/NrDlPdcpRxStats.txt"));
    nrHelper->EnableRlcSimpleTraces();
    nrHelper->EnablePdcpSimpleTraces();
    nrHelper->EnableDlMacSchedTraces();


    NS_ABORT_MSG_IF(gnbNetDev.GetN() != 1, "This diagnostic requires exactly one gNB");
    Ptr<NrGnbPhy> synnetqosPhy = NrHelper::GetGnbPhy(gnbNetDev.Get(0), 0);
    synnetqosRbTotal = synnetqosPhy->GetRbNum();
    synnetqosRbPerRbg = synnetqosPhy->GetNumRbPerRbg();
    synnetqosDciStream.open(outputDir + "/NrDlDciAssignments.csv", std::ios::out);
    NS_ABORT_MSG_IF(!synnetqosDciStream.is_open(), "Cannot create DCI output");
    synnetqosDciStream << "control_time_s,cellId,bwpId,RNTI,frame,sframe,slot,"
                         "symStart,numSym,harqId,ndi,rv,mcs,tbSize,rbgBits,"
                         "rbgCount,rbgTotal,rbPerRbg,rbTotal,scheduledPrbSymbols,"
                         "slotPrbSymbolFraction\n";
    bool synnetqosConnected = synnetqosPhy->TraceConnectWithoutContext(
        "GnbPhyTxedCtrlMsgsTrace", MakeCallback(&SynnetqosRecordDlDci));
    NS_ABORT_MSG_IF(!synnetqosConnected, "Missing PHY control-message trace");

    FlowMonitorHelper flowmonHelper;
    NodeContainer endpointNodes;
    endpointNodes.Add(remoteHost);
    endpointNodes.Add(ueNodes);

    Ptr<ns3::FlowMonitor> monitor = flowmonHelper.Install(endpointNodes);
    monitor->SetAttribute("DelayBinWidth", DoubleValue(0.001));
    monitor->SetAttribute("JitterBinWidth", DoubleValue(0.001));
    monitor->SetAttribute("PacketSizeBinWidth", DoubleValue(20));

    Ptr<Ipv4FlowClassifier> synnetqosFlowClassifier =
        DynamicCast<Ipv4FlowClassifier>(flowmonHelper.GetClassifier());
    NS_ABORT_MSG_IF(!synnetqosFlowClassifier, "Missing IPv4 flow classifier");
    std::string synnetqosSnapshotFile = outputDir + "/NrUdpFlowSnapshots.csv";
    {
        std::ofstream stream(synnetqosSnapshotFile, std::ios::out);
        NS_ABORT_MSG_IF(!stream.is_open(), "Cannot create UDP flow snapshots");
        stream << "observation_time_s,source,destination,tx_packets,rx_packets,"
                  "tx_bytes,rx_bytes,delay_sum_s,jitter_sum_s\n";
    }
    for (double second : {0.50, 0.98, 1.02, 1.58})
    {
        NS_ABORT_MSG_IF(second >= simTime.GetSeconds(),
                        "UDP flow observation must precede simulation end");
        Simulator::Schedule(Seconds(second), &SynnetqosRecordUdpFlowSnapshot,
                            monitor, synnetqosFlowClassifier, synnetqosSnapshotFile);
    }

    Simulator::Schedule(Seconds(0.70), &SynnetqosRecordUeIpRnti,
                        ueLowLatNetDev, ueLowLatIpIface, ueVoiceNetDev, ueVoiceIpIface,
                        outputDir + "/NrUeIpRnti.csv");

    Simulator::Schedule(Seconds(0.71), &SynnetqosRecordRadioGeometry,
                        gnbNetDev, ueLowLatNetDev, ueLowLatIpIface,
                        ueVoiceNetDev, ueVoiceIpIface,
                        outputDir + "/NrRadioGeometry.csv");

    synnetqosPositionStream.open(outputDir + "/NrUeMotion.csv", std::ios::out);
    NS_ABORT_MSG_IF(!synnetqosPositionStream.is_open(), "Cannot create UE position records");
    synnetqosPositionStream << "time_ns,ue_ipv4,RNTI,ue_x_m,ue_y_m,ue_z_m,"
                              "velocity_x_mps,velocity_y_mps,velocity_z_mps,distance_3d_m\n";
    for (int64_t ms = 800; ms < simTime.GetMilliSeconds(); ms += 50)
    {
        Simulator::Schedule(MilliSeconds(ms), &SynnetqosRecordUePositions,
                            gnbNetDev, ueLowLatNetDev, ueLowLatIpIface,
                            ueVoiceNetDev, ueVoiceIpIface);
    }

    Simulator::Stop(simTime);
    Simulator::Run();
    synnetqosUdpEvents.flush();
    NS_ABORT_MSG_IF(!synnetqosUdpEvents.good(), "Cannot flush UDP event trace");
    synnetqosUdpEvents.close();
    synnetqosPositionStream.flush();
    NS_ABORT_MSG_IF(!synnetqosPositionStream.good(), "Cannot flush UE position records");
    synnetqosPositionStream.close();

    /*
     * To check what was installed in the memory, i.e., BWPs of gNB Device, and its configuration.
     * Example is: Node 1 -> Device 0 -> BandwidthPartMap -> {0,1} BWPs -> NrGnbPhy -> Numerology,
    GtkConfigStore config;
    config.ConfigureAttributes ();
    */

    // Print per-flow statistics
    monitor->CheckForLostPackets();
    Ptr<Ipv4FlowClassifier> classifier =
        DynamicCast<Ipv4FlowClassifier>(flowmonHelper.GetClassifier());
    FlowMonitor::FlowStatsContainer stats = monitor->GetFlowStats();

    double averageFlowThroughput = 0.0;
    double averageFlowDelay = 0.0;

    std::ofstream outFile;
    std::string filename = outputDir + "/" + simTag;
    outFile.open(filename.c_str(), std::ofstream::out | std::ofstream::trunc);
    if (!outFile.is_open())
    {
        std::cerr << "Can't open file " << filename << std::endl;
        return 1;
    }

    outFile.setf(std::ios_base::fixed);

    double flowDuration = (simTime - udpAppStartTime).GetSeconds();
    for (auto i = stats.begin(); i != stats.end(); ++i)
    {
        Ipv4FlowClassifier::FiveTuple t = classifier->FindFlow(i->first);
        std::stringstream protoStream;
        protoStream << (uint16_t)t.protocol;
        if (t.protocol == 6)
        {
            protoStream.str("TCP");
        }
        if (t.protocol == 17)
        {
            protoStream.str("UDP");
        }
        outFile << "Flow " << i->first << " (" << t.sourceAddress << ":" << t.sourcePort << " -> "
                << t.destinationAddress << ":" << t.destinationPort << ") proto "
                << protoStream.str() << "\n";
        outFile << "  Tx Packets: " << i->second.txPackets << "\n";
        outFile << "  Tx Bytes:   " << i->second.txBytes << "\n";
        outFile << "  TxOffered:  " << i->second.txBytes * 8.0 / flowDuration / 1000.0 / 1000.0
                << " Mbps\n";
        outFile << "  Rx Bytes:   " << i->second.rxBytes << "\n";
        if (i->second.rxPackets > 0)
        {
            // Measure the duration of the flow from receiver's perspective
            averageFlowThroughput += i->second.rxBytes * 8.0 / flowDuration / 1000 / 1000;
            averageFlowDelay += 1000 * i->second.delaySum.GetSeconds() / i->second.rxPackets;

            outFile << "  Throughput: " << i->second.rxBytes * 8.0 / flowDuration / 1000 / 1000
                    << " Mbps\n";
            outFile << "  Mean delay:  "
                    << 1000 * i->second.delaySum.GetSeconds() / i->second.rxPackets << " ms\n";
            // outFile << "  Mean upt:  " << i->second.uptSum / i->second.rxPackets / 1000/1000 << "
            // Mbps \n";
            outFile << "  Mean jitter:  "
                    << 1000 * i->second.jitterSum.GetSeconds() / i->second.rxPackets << " ms\n";
        }
        else
        {
            outFile << "  Throughput:  0 Mbps\n";
            outFile << "  Mean delay:  0 ms\n";
            outFile << "  Mean jitter: 0 ms\n";
        }
        outFile << "  Rx Packets: " << i->second.rxPackets << "\n";
    }

    outFile << "\n\n  Mean flow throughput: " << averageFlowThroughput / stats.size() << "\n";
    outFile << "  Mean flow delay: " << averageFlowDelay / stats.size() << "\n";

    outFile.close();

    std::ifstream f(filename.c_str());

    if (f.is_open())
    {
        std::cout << f.rdbuf();
    }

    Simulator::Destroy();
    return 0;
}
