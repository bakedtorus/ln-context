"""EnvironmentDescriptor — «어떤 종류의 환경인가»를 관측해 결정론적 키로 접는다.

프로필(설정·자격 참조)은 **유사한 환경끼리 공유**한다: 같은 이미지의
복제본 열 개가 같은 프로필을 읽는 것은 정상이고, 호스트와 그 위의 VM·컨테이너는
서로 다른 프로필을 읽어야 한다. 그 «같음»의 기준이 이 기술자다 — OS 계열·기계의 본래
아키텍처·배포판, 관측된 VM·컨테이너 유형의 중첩과 가상환경 세부 값의 폴백을 정규화한
값이고, 실행마다 새로 나는 것(PID·부팅 ID·무작위 UUID·cwd·주소)은 넣지 않는다.


★**환경은 물리·운영체제 환경이다**: 키는 호스트·VM·컨테이너의 층만으로
짓는다. 파이썬 구현·판·venv/conda 유형과 prefix 는 기술자에 계속 모으되 진단 값일 뿐이라,
같은 물리·운영체제 환경에서는 어느 인터프리터로 돌든 같은 프로필을 고른다. 인터프리터
마다 갈라야 하는 것(pycache·잠금·PID·소켓)은 실행 영역이 맡는다.

★**제자리 업데이트는 키를 바꾸지 않는다**: 키에는 배포판의 이름(Linux 의
os-release ID, ``macos``, ``windows``)과 이미지 식별값(IMAGE_ID)만 싣고, OS·배포판의 판과
IMAGE_VERSION 은 관측 값 그대로 기술자에 남아 진단에만 보인다. 판을 떼는 일은
:meth:`EnvironmentDescriptor.canonical_document` 한 자리에서 하고 관측 함수는 «이름:판» 을 그대로
답한다.

★**키의 아키텍처는 기계·OS 의 본래 아키텍처다**: 실행 파일의 아키텍처가 아니다.
macOS 에서 Rosetta 로 번역되어 도는 x86_64 프로세스(``sysctl.proc_translated`` 가 1)는 arm64 로,
Windows 에서 에뮬레이션으로 도는 프로세스는 ``IsWow64Process2`` 가 답하는 본래 기계 아키텍처로
읽는다. 본래 아키텍처를 못 읽으면 프로세스 아키텍처를 쓰되 그 층을 ``unavailable`` 출처와 함께
진단에 드러낸다. 프로세스 아키텍처는 진단 값으로만 남는다. 플랫폼 의존 읽기는 :func:`_native_architecture` 한 함수에 모여 있다.

★**모르는 것은 모른다고 적는다.** 층마다 ``detected``·``not_detected``·``unavailable``
셋 중 하나이고 권한 거절·도구 부재·시간 초과는 «native 확정»이 아니라 ``unavailable``
이다 — 그것도 값이라 키에 결정론적으로 실린다. 가상환경의 세부 값은 명시된 안정
라벨 → 관측 가능한 안정 이미지 식별값 → 유형만의 차례로 물러서며 어느 단계였는지를
보존한다. 유형만 같아 같은 프로필이 선택되는 것은 허용된 결과다.

★**진단 보조값은 키 밖이다.** 호스트명·머신 ID·UID·venv 절대경로는 «왜 이 키인가»를
읽는 사람을 위해 진단에만 싣는다 — 키에 넣으면 복제본 공유가 불필요하게 깨진다.

★기능 ⊥ 관측: 실제 읽기는 :class:`EnvironmentProbe` 하나가 지고, 판정은
그 관측값만 받는 순수 함수다 — 시험은 관측값을 주입하고, OS 별 실제 어댑터는 지원
환경에서 따로 검증한다.
"""

from __future__ import annotations

import hashlib
import json
import platform as platform_module
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple

from lnportableio.text_file import read_text_replacing_undecodable
from lnportableio.child_output import decode_platform_tool_output

# 기술자의 판 — 필드나 정규화가 바뀌면 올린다(키가 바뀌는 변경이다).
DESCRIPTOR_SCHEMA_VERSION = 3

# 층의 상태 셋.
STATE_DETECTED = "detected"
STATE_NOT_DETECTED = "not_detected"
STATE_UNAVAILABLE = "unavailable"

# 가상환경 세부 값의 폴백 단계 셋.
FALLBACK_LABEL = "explicit_label"
FALLBACK_IMAGE = "image_identifier"
FALLBACK_TYPE = "type_only"

# 사람이 «이 환경들은 같다»고 말하는 명시 라벨 — 관측보다 앞선다.
ENV_ENVIRONMENT_LABEL = "LN_CONTEXT_ENVIRONMENT_LABEL"

# 관측 명령 하나에 주는 시간.
PROBE_TIMEOUT_SECONDS = 3.0

OS_LINUX = "linux"
OS_MACOS = "macos"
OS_WINDOWS = "windows"


@dataclass(frozen=True)
class Observation:
    """층 하나의 관측 — 상태 · 값 · 출처."""

    state: str
    value: str = ""
    source: str = ""

    @classmethod
    def detected(cls, value: str, source: str) -> "Observation":
        return cls(STATE_DETECTED, value, source)

    @classmethod
    def absent(cls, source: str) -> "Observation":
        return cls(STATE_NOT_DETECTED, "", source)

    @classmethod
    def unavailable(cls, source: str) -> "Observation":
        return cls(STATE_UNAVAILABLE, "", source)

    def keyed(self) -> str:
        """키에 실리는 값 — 상태가 값의 일부다."""
        return self.value if self.state == STATE_DETECTED else self.state


@dataclass(frozen=True)
class EnvironmentDescriptor:
    """정규화된 기술자 — 키와 진단이 여기서 나온다."""

    os_family: str
    # 키의 아키텍처 — 기계·OS 의 본래 아키텍처, 못 읽었으면 프로세스 아키텍처.
    architecture: str
    # 본래 아키텍처 읽기의 관측 — 못 읽었으면 unavailable 과 그 출처.
    native_architecture: Observation
    # 이 프로세스(실행 파일)의 아키텍처 — 진단 값이다.
    process_architecture: str
    distribution: Observation
    virtual_machine: Observation
    container: Observation
    python_implementation: str
    python_version: str
    python_environment: Observation
    # 가상환경 세부 값과 그 폴백 단계.
    environment_detail: Observation
    fallback_stage: str
    # 진단 보조값 — 키 밖.
    diagnostics: Dict[str, str] = field(default_factory=dict)

    def canonical_document(self) -> Dict[str, Any]:
        """키의 재료 — 필드명·판을 품은 정규 문서. 물리·운영체제 층만 싣는다.

        파이썬 층과 진단 보조값은 없다. 배포판은 이름만, 이미지 식별값 폴백은 IMAGE_ID 만
        싣는다 — 제자리 업데이트가 키를 바꾸지 않는다. 명시 라벨과 유형만 폴백은
        관측 그대로다.
        """
        detail = self.environment_detail.keyed()
        if self.fallback_stage == FALLBACK_IMAGE:
            detail = _without_release(detail)
        return {
            "schema_version": DESCRIPTOR_SCHEMA_VERSION,
            "os": {
                "family": self.os_family,
                "architecture": self.architecture,
                "distribution": _without_release(self.distribution.keyed()),
            },
            "virtualization": {
                "virtual_machine": self.virtual_machine.keyed(),
                "container": self.container.keyed(),
                "detail": detail,
            },
        }

    def canonical_json(self) -> str:
        return _canonical_json(self.canonical_document())

    def key(self) -> str:
        """환경 키 — 정규 JSON 의 SHA-256. 같은 기술자는 같은 키다."""
        return _sha256(self.canonical_json())

    def diagnostic_lines(self) -> Tuple[str, ...]:
        """«왜 이 키인가» — 층별 상태·출처와 폴백 단계."""
        layers = (
            ("native_architecture", self.native_architecture),
            ("distribution", self.distribution),
            ("virtual_machine", self.virtual_machine),
            ("container", self.container),
            ("python_environment", self.python_environment),
            ("environment_detail", self.environment_detail),
        )
        lines = [
            f"os {self.os_family}/{self.architecture} · python "
            f"{self.python_implementation} {self.python_version}",
        ]
        for name, observation in layers:
            shown = observation.value if observation.state == STATE_DETECTED else "-"
            lines.append(
                f"{name}: {observation.state} {shown} (from {observation.source or 'nothing'})"
            )
        lines.append(f"fallback stage: {self.fallback_stage}")
        lines.append(
            f"process architecture: {self.process_architecture} (diagnostic only)"
        )
        lines.append(
            "python implementation, version and environment are diagnostic only "
            "(not in the key)"
        )
        lines.append(
            "the os, distribution and image release are diagnostic only "
            "(the key carries the names)"
        )
        for name in sorted(self.diagnostics):
            lines.append(f"{name}: {self.diagnostics[name]} (diagnostic only)")
        return tuple(lines)


def _without_release(keyed: str) -> str:
    """«이름:판» 에서 이름만 — 배포판 ID·IMAGE_ID 는 쌍점을 품지 않는다(os-release 규격)."""
    return keyed.split(":", 1)[0]


def _canonical_json(document: Mapping[str, Any]) -> str:
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EnvironmentProbe:
    """실제 관측 — 파일 읽기 · 플랫폼 조회 · 짧은 읽기 전용 명령. 시험은 이것을 대체한다."""

    def __init__(self, environ: Mapping[str, str]) -> None:
        # 환경은 경계가 준다 — 여기서 프로세스 환경을 열지 않는다.
        self._environ: Mapping[str, str] = environ

    def environ(self) -> Mapping[str, str]:
        return self._environ

    def platform(self) -> str:
        return sys.platform

    def machine(self) -> str:
        return platform_module.machine()

    def windows_native_machine(self) -> Optional[int]:
        """Windows 의 본래 기계 아키텍처 — ``IsWow64Process2`` 의 nativeMachine(IMAGE_FILE_MACHINE_*).

        Windows 가 아니거나 그 함수가 없거나(Windows 10 v1709 이전) 호출이 실패하면 ``None`` 이다.
        """
        if sys.platform != "win32":
            return None
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            query = kernel32.IsWow64Process2
            current = kernel32.GetCurrentProcess
        except (AttributeError, ImportError, OSError):
            return None
        current.restype = wintypes.HANDLE
        query.argtypes = (
            wintypes.HANDLE, ctypes.POINTER(wintypes.USHORT), ctypes.POINTER(wintypes.USHORT),
        )
        query.restype = wintypes.BOOL
        process_machine = wintypes.USHORT(0)
        native_machine = wintypes.USHORT(0)
        if not query(current(), ctypes.byref(process_machine), ctypes.byref(native_machine)):
            return None
        return int(native_machine.value)

    def python_implementation(self) -> str:
        return platform_module.python_implementation()

    def python_version(self) -> Tuple[int, int]:
        return sys.version_info[0], sys.version_info[1]

    def prefixes(self) -> Tuple[str, str]:
        return sys.prefix, getattr(sys, "base_prefix", sys.prefix)

    def read_file(self, path: str) -> Optional[str]:
        """파일 하나 — 없거나 못 읽으면 ``None`` (둘의 구별은 :meth:`exists` 가)."""
        try:
            return read_text_replacing_undecodable(Path(path))
        except OSError:
            return None

    def exists(self, path: str) -> Optional[bool]:
        """있는가 — 권한으로 알 수 없으면 ``None``."""
        try:
            return Path(path).exists()
        except OSError:
            return None

    def run(self, *command: str) -> Optional[str]:
        """읽기 전용 명령 하나의 stdout — 실행 불가·실패·시간 초과·플랫폼 인코딩으로 못 푸는 출력은 ``None``.

        명령은 운영체제 자체의 도구(sysctl·sw_vers·systemd-detect-virt)라 플랫폼의 출력 인코딩으로 푼다.
        """
        try:
            done = subprocess.run(
                command, capture_output=True, check=False,
                timeout=PROBE_TIMEOUT_SECONDS,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0:
            return None
        try:
            return decode_platform_tool_output(done.stdout)
        except UnicodeDecodeError:
            return None

    def hostname(self) -> str:
        return platform_module.node()


def describe_environment(probe: EnvironmentProbe) -> EnvironmentDescriptor:
    """관측 하나 → 기술자 하나. 순수(관측은 전부 *probe* 가 준다)."""
    reader = probe
    family = _os_family(reader.platform())
    process_architecture = _architecture(reader.machine())
    architecture, native_architecture = _native_architecture(
        reader, family, process_architecture,
    )
    distribution = _distribution(reader, family)
    virtual_machine = _virtual_machine(reader, family)
    container = _container(reader, family)
    python_environment = _python_environment(reader)
    detail, stage = _environment_detail(reader, family, virtual_machine, container)
    major, minor = reader.python_version()
    diagnostics = {"hostname": reader.hostname()}
    prefix, _base = reader.prefixes()
    diagnostics["python_prefix"] = prefix
    return EnvironmentDescriptor(
        os_family=family,
        architecture=architecture,
        native_architecture=native_architecture,
        process_architecture=process_architecture,
        distribution=distribution,
        virtual_machine=virtual_machine,
        container=container,
        python_implementation=reader.python_implementation().lower(),
        python_version=f"{major}.{minor}",
        python_environment=python_environment,
        environment_detail=detail,
        fallback_stage=stage,
        diagnostics=diagnostics,
    )


# ------------------------------------------------------------------ 층들


def _os_family(system: str) -> str:
    if system == "win32":
        return OS_WINDOWS
    if system == "darwin":
        return OS_MACOS
    if system.startswith("linux"):
        return OS_LINUX
    return system.lower() or "unknown"


def _architecture(machine: str) -> str:
    lowered = machine.lower()
    if lowered in ("x86_64", "amd64"):
        return "x86_64"
    if lowered in ("arm64", "aarch64"):
        return "arm64"
    return lowered or "unknown"


# IsWow64Process2 의 nativeMachine 값(IMAGE_FILE_MACHINE_*) → 정규 이름.
_WINDOWS_MACHINES: Mapping[int, str] = {
    0x8664: "x86_64",
    0xAA64: "arm64",
    0x014C: "x86",
    0x01C4: "arm",
}


def _native_architecture(
    reader: EnvironmentProbe, family: str, process_architecture: str,
) -> Tuple[str, Observation]:
    """기계·OS 의 본래 아키텍처 — (키에 실을 값, 그 읽기의 관측).

    플랫폼 의존 읽기는 이 함수 하나에 모은다. macOS 는 ``sysctl.proc_translated`` 가 1 이면
    Rosetta 번역 실행이라 arm64 이고 0 이면 프로세스 아키텍처가 곧 본래 것이다. Windows 는
    ``IsWow64Process2`` 의 nativeMachine 이다. Linux 의 ``uname`` 기계 값은 커널의 것이라 그대로
    본래 아키텍처다. 못 읽으면 프로세스 아키텍처를 쓰고 관측은 unavailable 과 출처를 남긴다 —
    «본래 것을 확인했다»고 꾸미지 않는다.
    """
    if family == OS_MACOS:
        source = "sysctl sysctl.proc_translated"
        answer = reader.run("sysctl", "-n", "sysctl.proc_translated")
        if answer is None:
            return process_architecture, Observation.unavailable(source)
        value = answer.strip()
        if value == "1":
            return "arm64", Observation.detected("arm64", source + " = 1 (Rosetta)")
        if value == "0":
            return process_architecture, Observation.detected(
                process_architecture, source + " = 0",
            )
        return process_architecture, Observation.unavailable(f"{source} answered {value!r}")
    if family == OS_WINDOWS:
        source = "IsWow64Process2"
        machine = reader.windows_native_machine()
        if machine is None:
            return process_architecture, Observation.unavailable(source)
        name = _WINDOWS_MACHINES.get(machine, f"machine-0x{machine:04x}")
        return name, Observation.detected(name, f"{source} native machine 0x{machine:04x}")
    if family == OS_LINUX:
        return process_architecture, Observation.detected(process_architecture, "uname machine")
    return process_architecture, Observation.unavailable("no supported probe on this platform")


def _distribution(reader: EnvironmentProbe, family: str) -> Observation:
    """배포판 ID 와 주요 판 — Linux 의 os-release, macOS·Windows 는 OS 주 판."""
    if family == OS_LINUX:
        source = "/etc/os-release"
        text = reader.read_file(source)
        if text is None:
            return Observation.unavailable(source)
        fields = _os_release(text)
        identifier = fields.get("ID", "")
        if not identifier:
            return Observation.absent(source)
        version = fields.get("VERSION_ID", "").split(".")[0]
        return Observation.detected(
            f"{identifier}:{version}" if version else identifier, source
        )
    if family == OS_MACOS:
        release = reader.run("sw_vers", "-productVersion")
        if release is None:
            return Observation.unavailable("sw_vers")
        return Observation.detected(
            f"macos:{release.strip().split('.')[0]}", "sw_vers"
        )
    if family == OS_WINDOWS:
        return Observation.detected(
            f"windows:{platform_module.release()}", "platform.release"
        )
    return Observation.absent("platform")


def _os_release(text: str) -> Dict[str, str]:
    fields: Dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line or line.lstrip().startswith("#"):
            continue
        name, _, value = line.partition("=")
        fields[name.strip()] = value.strip().strip('"').strip("'")
    return fields


_VM_VENDORS: Tuple[Tuple[str, str], ...] = (
    ("vmware", "vmware"),
    ("virtualbox", "virtualbox"),
    ("innotek", "virtualbox"),
    ("qemu", "qemu"),
    ("kvm", "kvm"),
    ("parallels", "parallels"),
    ("xen", "xen"),
    ("microsoft corporation", "hyperv"),
    ("amazon ec2", "ec2"),
    ("google compute engine", "gce"),
    ("apple virtualization", "apple"),
)


def _virtual_machine(reader: EnvironmentProbe, family: str) -> Observation:
    if family == OS_LINUX:
        detected = reader.run("systemd-detect-virt", "--vm")
        if detected is not None:
            value = detected.strip()
            if value and value != "none":
                return Observation.detected(value, "systemd-detect-virt")
            if not value:
                # 성공했는데 아무것도 안 적혔다 — «없다»가 아니라 «못 읽었다»다:
                # 빈 출력은 관측의 부재이지 관측된 부재가 아니다.
                return Observation.unavailable("systemd-detect-virt (empty output)")
            return Observation.absent("systemd-detect-virt")
        source = "/sys/class/dmi/id/sys_vendor+product_name"
        vendor = reader.read_file("/sys/class/dmi/id/sys_vendor")
        product = reader.read_file("/sys/class/dmi/id/product_name")
        if vendor is None and product is None:
            cpuinfo = reader.read_file("/proc/cpuinfo")
            if cpuinfo is None:
                return Observation.unavailable(source)
            if " hypervisor" in cpuinfo or "\thypervisor" in cpuinfo:
                return Observation.detected("vm", "/proc/cpuinfo hypervisor flag")
            return Observation.absent("/proc/cpuinfo")
        haystack = f"{vendor or ''} {product or ''}".lower()
        for needle, name in _VM_VENDORS:
            if needle in haystack:
                return Observation.detected(name, source)
        return Observation.absent(source)
    if family == OS_MACOS:
        answer = reader.run("sysctl", "-n", "kern.hv_vmm_present")
        if answer is None:
            return Observation.unavailable("sysctl kern.hv_vmm_present")
        value = answer.strip()
        if value == "1":
            return Observation.detected("vm", "sysctl kern.hv_vmm_present")
        if value != "0":
            return Observation.unavailable(
                f"sysctl kern.hv_vmm_present answered {value!r}"
            )
        return Observation.absent("sysctl kern.hv_vmm_present")
    # Windows 는 지원된 읽기 전용 수단이 이 판에 없다 — native 라고 꾸미지 않는다.
    return Observation.unavailable("no supported probe on this platform")


def _container(reader: EnvironmentProbe, family: str) -> Observation:
    if family != OS_LINUX:
        # 컨테이너는 Linux 의 것이다 — 다른 OS 에서는 관측 없이 «없음»이 참이다.
        return Observation.absent("platform")
    # 양성 신호를 **전부** 모은 뒤 판정한다 — 먼저 만난 것으로 나가면 서로 다른
    # 신호가 섞인 자리를 못 본다.
    signals: List[Tuple[str, str]] = []
    unreadable: List[str] = []
    declared = reader.environ().get("container", "").strip()
    if declared:
        signals.append((declared.lower(), "env container"))
    for path, name in (("/.dockerenv", "docker"), ("/run/.containerenv", "podman")):
        seen = reader.exists(path)
        if seen is None:
            unreadable.append(path)
        elif seen:
            signals.append((name, path))
    cgroup = reader.read_file("/proc/1/cgroup")
    if cgroup is None:
        unreadable.append("/proc/1/cgroup")
    else:
        lowered = cgroup.lower()
        for needle, name in (
            ("kubepods", "kubernetes"), ("docker", "docker"), ("containerd", "containerd"),
            ("lxc", "lxc"), ("podman", "podman"),
        ):
            if needle in lowered:
                signals.append((name, "/proc/1/cgroup"))
                break
    kinds = {name for name, _source in signals}
    if len(kinds) > 1:
        # 서로 다른 유형이 함께 보인다 — 어느 것이 이 환경인지 모른다.
        return Observation.unavailable(
            "conflicting container signals: "
            + " · ".join(f"{name} from {source}" for name, source in sorted(signals))
        )
    if kinds:
        name = kinds.pop()
        return Observation.detected(
            name, " · ".join(source for _name, source in signals)
        )
    if unreadable:
        # 양성 신호가 없는데 볼 자리를 못 봤다 — «컨테이너가 아니다»가 아니다.
        return Observation.unavailable("could not read " + " · ".join(unreadable))
    return Observation.absent("/proc/1/cgroup")


def _python_environment(reader: EnvironmentProbe) -> Observation:
    environ = reader.environ()
    prefix, base = reader.prefixes()
    if environ.get("CONDA_PREFIX", "").strip() or (
        reader.exists(str(Path(prefix) / "conda-meta")) is True
    ):
        return Observation.detected("conda", "CONDA_PREFIX or conda-meta")
    if prefix != base:
        return Observation.detected("venv", "sys.prefix != sys.base_prefix")
    return Observation.absent("sys.prefix")


def _environment_detail(
    reader: EnvironmentProbe, family: str, virtual_machine: Observation,
    container: Observation,
) -> Tuple[Observation, str]:
    """가상환경의 세부 값 — 명시 라벨 → 안정 이미지 식별값 → 유형만."""
    label = reader.environ().get(ENV_ENVIRONMENT_LABEL, "").strip()
    if label:
        return Observation.detected(label, ENV_ENVIRONMENT_LABEL), FALLBACK_LABEL
    if family == OS_LINUX:
        text = reader.read_file("/etc/os-release")
        if text is not None:
            fields = _os_release(text)
            image = fields.get("IMAGE_ID", "")
            if image:
                version = fields.get("IMAGE_VERSION", "")
                return (
                    Observation.detected(
                        f"{image}:{version}" if version else image,
                        "/etc/os-release IMAGE_ID",
                    ),
                    FALLBACK_IMAGE,
                )
    kinds = [
        one.value for one in (virtual_machine, container)
        if one.state == STATE_DETECTED
    ]
    if kinds:
        return Observation.detected("+".join(kinds), "type of virtualization"), FALLBACK_TYPE
    return Observation.absent("no virtualization observed"), FALLBACK_TYPE


__all__ = [
    "DESCRIPTOR_SCHEMA_VERSION",
    "ENV_ENVIRONMENT_LABEL",
    "EnvironmentDescriptor",
    "EnvironmentProbe",
    "FALLBACK_IMAGE",
    "FALLBACK_LABEL",
    "FALLBACK_TYPE",
    "OS_LINUX",
    "OS_MACOS",
    "OS_WINDOWS",
    "Observation",
    "STATE_DETECTED",
    "STATE_NOT_DETECTED",
    "STATE_UNAVAILABLE",
    "describe_environment",
]
