# Build the scenario with a record of every start, stop and expiry of the RLC reordering timer.
#
#     python simulators/ns3_lena/build_timer_trace.py FOLDER --ns3 ~/simulators/ns-3.48
#
# The trace is added to the scenario and to two 5G-LENA source files, which are compiled into FOLDER.
# The ns-3 tree stays as it is. The script needs ns-3.48 with 5G-LENA v5.1, configured with Ninja and Clang
# on macOS, and the scenario already built from its scratch folder.

from __future__ import annotations

import argparse
import shlex
import subprocess
from pathlib import Path

TARGET = "ns3.48-synnetqos-nr-ue-mobility"
SCENARIO = Path(__file__).resolve().parent / "synnetqos-nr-ue-mobility.cc"

TRACE = (
    "\n"
    "#include <cstdio>\n"
    "namespace ns3 {\n"
    "extern thread_local bool inExpiry;\n"
    "inline void TraceUm(unsigned rnti,unsigned lcid,const char* kind) {\n"
    '    static FILE* fp=std::fopen("um.csv","w");\n'
    "    if (!fp) std::abort();\n"
    '    std::fprintf(fp,"%lld,%u,%u,%s\\n",(long long)Simulator::Now().GetNanoSeconds(),rnti,lcid,kind);\n'
    "}\n"
    "}\n"
)

# Clock offsets of 0.5 ms between the four users, in an order that depends on the run.
OFFSETS = (
    "if (phase == 0) clientApps.Start(udpAppStartTime);\n"
    "    else {\n"
    "        for(uint32_t i=0; i<clientApps.GetN(); ++i) {\n"
    "            uint32_t offset = (i + phase - 1) % 4;\n"
    "            clientApps.Get(i)->SetStartTime(udpAppStartTime + MicroSeconds(offset*500*scale));\n"
    "        }\n"
    "    }"
)


def replace_once(text: str, old: str, new: str) -> str:
    # Replace a passage that must occur exactly once.
    if text.count(old) != 1:
        raise ValueError(f"Expected this passage once, found it {text.count(old)} times: {old!r}")
    return text.replace(old, new)


def changed_scenario(text: str) -> str:
    # Add the options periodScale and phase to the scenario.
    text = replace_once(
        text,
        "CommandLine cmd;",
        "uint32_t scale = 1, phase = 0;\n    CommandLine cmd;\n"
        '    cmd.AddValue("periodScale","UDP interval multiplier",scale);\n'
        '    cmd.AddValue("phase","Clock offset group",phase);',
    )
    text = replace_once(
        text,
        "// setup the nr simulation",
        "lambdaBe /= scale; lambdaULL /= scale;\n    // setup the nr simulation",
    )
    return replace_once(text, "clientApps.Start(udpAppStartTime);", OFFSETS)


def with_trace(text: str) -> str:
    # Insert the trace function in front of the ns3 namespace.
    place = text.index("namespace ns3")
    return text[:place] + TRACE + text[place:]


def changed_rlc_um(text: str) -> str:
    # Record starts, stops and expiries of the reordering timer.
    text = with_trace(text)
    text = replace_once(
        text,
        "NrRlcUm::ExpireReorderingTimer()\n{",
        'NrRlcUm::ExpireReorderingTimer()\n{\n    TraceUm(m_rnti,m_lcid,"expire"); inExpiry=true;',
    )
    text = replace_once(
        text,
        "\n}\n\nvoid\nNrRlcUm::ExpireBsrTimer",
        "\n    inExpiry=false;\n}\n\nvoid\nNrRlcUm::ExpireBsrTimer",
    )
    text = text.replace(
        "m_reorderingTimer.Cancel();",
        'if (m_reorderingTimer.IsPending()) TraceUm(m_rnti,m_lcid,"cancel");\n    m_reorderingTimer.Cancel();',
    )
    text = text.replace(
        "m_reorderingTimer =\n",
        'TraceUm(m_rnti,m_lcid,"start");\n            m_reorderingTimer =\n',
    )
    if text.count('lcid,"start"') != 2:
        raise ValueError("Expected two places that start the reordering timer")
    return text


def changed_rlc(text: str) -> str:
    # Record every packet handed to PDCP and whether an expiry released it.
    text = replace_once(
        with_trace(text),
        "m_rlcSapUser->ReceivePdcpPdu(sdu);",
        'TraceUm(m_rnti,m_lcid,inExpiry ? "expiry_delivery" : "delivery");\n        m_rlcSapUser->ReceivePdcpPdu(sdu);',
    )
    return text + "\nnamespace ns3 { thread_local bool inExpiry=false; }\n"


def build(folder: Path, ns3: Path) -> Path:
    # Compile the changed files and link them with the unchanged rest of the installed build.
    folder.mkdir(parents=True, exist_ok=True)
    cache = ns3 / "cmake-cache"
    model = ns3 / "contrib/nr/model"
    installed = ns3 / "scratch" / SCENARIO.name
    if installed.read_bytes() != SCENARIO.read_bytes():
        raise ValueError(f"{installed} differs from {SCENARIO}")
    commands = subprocess.run(
        ["ninja", "-t", "commands", TARGET], cwd=cache, capture_output=True, text=True, check=True
    ).stdout.splitlines()

    objects = {}
    for path, change in (
        (model / "nr-rlc-um.cc", changed_rlc_um),
        (model / "nr-rlc.cc", changed_rlc),
        (installed, changed_scenario),
    ):
        source = folder / path.name
        source.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")
        words = shlex.split(next(line for line in commands if line.endswith(f" -c {path}")))
        compiled = folder / f"{path.name}.o"
        objects[words[words.index("-o") + 1]] = str(compiled)
        words = words[: words.index("-Xclang")]
        words += [f"-I{path.parent}", "-o", str(compiled), "-c", str(source)]
        subprocess.run(words, cwd=cache, check=True)

    for name, place in (("libns3.48-nr.dylib", "lib"), (TARGET, "scratch")):
        output = f" -o {ns3 / 'build' / place / name} "
        words = shlex.split(next(line for line in commands if output in line).split("&&")[1])
        words = [objects.get(word, word) for word in words]
        words[words.index("-o") + 1] = str(folder / name)
        if name == TARGET:
            words.insert(1, "-Wl,-rpath,@executable_path")
        subprocess.run(words, cwd=cache, check=True)
    return folder / TARGET


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the scenario with a record of every start, stop and expiry of the RLC reordering timer."
    )
    parser.add_argument("folder", type=Path)
    parser.add_argument("--ns3", type=Path, default=Path.home() / "simulators/ns-3.48")
    options = parser.parse_args()
    print(build(options.folder.resolve(), options.ns3.expanduser().resolve()))


if __name__ == "__main__":
    main()
