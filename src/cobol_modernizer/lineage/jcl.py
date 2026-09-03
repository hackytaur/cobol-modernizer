"""JCL parsing: which program ran, reading which datasets.

JCL is what binds a program's internal DD name (`ASSIGN TO ACCTFILE`) to a
physical dataset (`AWS.M2.CARDDEMO.ACCTDATA.VSAM.KSDS`). Without it the
lineage graph stops at the program boundary and you cannot answer "which jobs
touch the account master".

Validated against CardDemo's 38 JCL members: DD names extracted here match the
`ASSIGN TO` names in the COBOL exactly for every program that has a job.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

# DDs the operating system consumes, not the program.
SYSTEM_DD = frozenset(
    {
        "STEPLIB",
        "JOBLIB",
        "SYSOUT",
        "SYSPRINT",
        "SYSIN",
        "SYSUDUMP",
        "SYSABEND",
        "SYSMDUMP",
        "SYSTSIN",
        "SYSTSPRT",
        "ABNLIGNR",
    }
)

# Utility programs that move data around but contain no business logic.
UTILITY_PGM = frozenset({"IEFBR14", "IDCAMS", "IEBGENER", "SORT", "ICETOOL", "DFSORT"})

_EXEC = re.compile(r"(\S+)?\s*EXEC\s+PGM=([A-Z0-9#@$]+)", re.I)
_DD = re.compile(r"(\S+)\s+DD\s+(.*)", re.I)
_DSN = re.compile(r"DSN=([A-Z0-9.\-#@$()]+)", re.I)
_LRECL = re.compile(r"LRECL=(\d+)", re.I)
_RECFM = re.compile(r"RECFM=(\w+)", re.I)
_DISP = re.compile(r"DISP=\(?\s*(\w+)", re.I)


@dataclass
class DDStatement:
    name: str
    dsn: str | None = None
    lrecl: int | None = None
    recfm: str | None = None
    disp: str | None = None

    @property
    def is_output(self) -> bool:
        """NEW/MOD means the step writes it; SHR/OLD means it reads it."""
        return (self.disp or "").upper() in {"NEW", "MOD"}

    @property
    def is_alternate_index(self) -> bool:
        """A VSAM alternate index path is a separate DD pointing at .AIX.PATH.

        CBACT04C's XREFFIL1 is one. This is the mainframe counterpart of the
        ALTERNATE RECORD KEY in the COBOL -- the same fact, recorded twice.
        """
        return ".AIX" in (self.dsn or "").upper()


@dataclass
class JobStep:
    step_name: str
    program: str
    dds: list[DDStatement] = field(default_factory=list)

    @property
    def is_utility(self) -> bool:
        return self.program in UTILITY_PGM


@dataclass
class Job:
    name: str
    source_file: str
    steps: list[JobStep] = field(default_factory=list)

    def steps_for(self, program: str) -> list[JobStep]:
        return [s for s in self.steps if s.program == program.upper()]


def _logical_statements(text: str) -> list[str]:
    """Join JCL continuations into one statement per logical line.

    A statement continues when it ends with a comma; the continuation line
    starts with `//` and whitespace. Comments (`//*`) and instream data are
    skipped. Note CardDemo's JCL uses CRLF line endings.
    """
    out: list[str] = []
    buffer = ""
    for raw in text.replace("\r", "").splitlines():
        if not raw.startswith("//") or raw.startswith("//*"):
            continue
        body = raw[2:72].rstrip()
        buffer = f"{buffer} {body.strip()}" if buffer else body
        if buffer.rstrip().endswith(","):
            buffer = buffer.rstrip()
            continue
        if buffer:
            out.append(buffer)
        buffer = ""
    if buffer:
        out.append(buffer)
    return out


def parse_jcl(path: str | Path) -> Job:
    path = Path(path)
    job = Job(name=path.stem.upper(), source_file=str(path))
    current: JobStep | None = None

    for statement in _logical_statements(path.read_text(errors="replace")):
        exec_match = _EXEC.match(statement)
        if exec_match:
            current = JobStep(
                step_name=(exec_match.group(1) or "").lstrip("/"),
                program=exec_match.group(2).upper(),
            )
            job.steps.append(current)
            continue

        dd_match = _DD.match(statement)
        if dd_match and current is not None:
            name = dd_match.group(1).lstrip("/").upper()
            if name in SYSTEM_DD:
                continue
            rest = dd_match.group(2)
            current.dds.append(
                DDStatement(
                    name=name,
                    dsn=(m.group(1) if (m := _DSN.search(rest)) else None),
                    lrecl=(int(m.group(1)) if (m := _LRECL.search(rest)) else None),
                    recfm=(m.group(1) if (m := _RECFM.search(rest)) else None),
                    disp=(m.group(1) if (m := _DISP.search(rest)) else None),
                )
            )
    return job


def parse_all(jcl_dir: str | Path) -> list[Job]:
    jcl_dir = Path(jcl_dir)
    members = sorted({*jcl_dir.glob("*.jcl"), *jcl_dir.glob("*.JCL")})
    return [parse_jcl(m) for m in members]
