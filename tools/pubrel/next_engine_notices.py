"""License notices for libraries the new engine contains but its generated notice.md does not list.

The AOSP build writes engine-next/notice.md and sbom.spdx.json from the modules that declare a license, so libraries
without a declaration and prebuilt files are missing there. config/next-engine-libraries.json registers them, with the
verbatim license texts in config/next-engine-licenses/. Packaging appends them to notice.md.

check_engine finds gaps in an engine built for the release being packaged:
- every .exe and .dll is either built from source (registry "built") or named by a library entry;
- every external repository on the link command of a built program (linkedLibraries in the build manifest, written by
  build-next.ps1) is a section of notice.md ("covered"), a library entry naming that program, or part of the toolchain
  ("toolchain");
- prebuilt files are the ones the notices were written for ("prebuilt": their SHA-256).
Header-only libraries, and files under another license inside a library, are on no link command: add those by hand.
"""
import hashlib
import json
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REGISTRY = HERE / "config/next-engine-libraries.json"
TEXTS = HERE / "config/next-engine-licenses"
HEADING = "## Libraries and licenses not listed above"
HELP = "See tools/pubrel/NEXT-SOURCE-OFFER.md"
FIELDS = {"name", "repo", "license", "source", "files", "texts"}
SHA256 = re.compile(r"[0-9a-f]{64}")


def plain_path(value):
    return (isinstance(value, str) and bool(value) and "\\" not in value and ":" not in value
            and all(part not in ("", ".", "..") for part in value.split("/")))


def load_registry(path=REGISTRY, texts=TEXTS):
    """The checked registry. Every text is present with the registered SHA-256, and no unregistered file lies beside them."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != 1:
        raise ValueError(f"{Path(path).name}: schema {data.get('schema')!r} is not 1")
    if not (isinstance(data.get("built"), list) and all(map(plain_path, data["built"]))):
        raise ValueError(f"{Path(path).name}: built is not a list of engine paths")
    for key in ("covered", "toolchain"):
        if not (isinstance(data.get(key), dict) and all(isinstance(v, str) and v for v in data[key].values())):
            raise ValueError(f"{Path(path).name}: {key} is not an object of texts")
    names, repos, used = set(), set(data["covered"]) | set(data["toolchain"]), {}
    for entry in data.get("libraries") or [None]:
        if not isinstance(entry, dict) or set(entry) - {"note"} != FIELDS:
            raise ValueError(f"{Path(path).name}: a library entry needs exactly {', '.join(sorted(FIELDS))} and may have note")
        name = entry["name"]
        if name in names or entry["repo"] in repos:
            raise ValueError(f"{Path(path).name}: {name} ({entry['repo']}) is registered twice")
        names.add(name)
        repos.add(entry["repo"])
        if not entry["source"].startswith("https://") or not entry["license"].strip():
            raise ValueError(f"{Path(path).name}: {name} needs a license and an https source")
        if not entry["files"] or not all(map(plain_path, entry["files"])) or len(set(entry["files"])) != len(entry["files"]):
            raise ValueError(f"{Path(path).name}: {name} has no valid list of engine files")
        if not isinstance(entry["texts"], dict) or not entry["texts"]:
            raise ValueError(f"{Path(path).name}: {name} has no license text")
        for text, digest in entry["texts"].items():
            if not plain_path(text) or not SHA256.fullmatch(str(digest)) or used.setdefault(text, digest) != digest:
                raise ValueError(f"{Path(path).name}: {name} has an invalid license text record {text!r}")
    files = {f for entry in data["libraries"] for f in entry["files"]}
    if not isinstance(data.get("prebuilt"), dict) or not all(
            f in files and SHA256.fullmatch(str(digest)) for f, digest in data["prebuilt"].items()):
        raise ValueError(f"{Path(path).name}: prebuilt is not an object of registered files and their SHA-256")
    for text, digest in used.items():
        file = Path(texts) / text
        if not file.is_file():
            raise ValueError(f"License text {text} is missing")
        if hashlib.sha256(file.read_bytes()).hexdigest() != digest:
            raise ValueError(f"License text {text} differs from its registered SHA-256")
    extra = sorted(p.relative_to(texts).as_posix() for p in Path(texts).rglob("*")
                   if p.is_file() and p.name != ".gitattributes" and p.relative_to(texts).as_posix() not in used)
    if extra:
        raise ValueError("Unregistered license texts: " + ", ".join(extra))
    return data


def check_programs(members, registry):
    """Every program file of the engine is registered. members: paths relative to the engine directory."""
    known = {f.casefold() for f in registry["built"]}
    known.update(f.casefold() for entry in registry["libraries"] for f in entry["files"])
    missing = sorted(m for m in members if m.casefold().endswith((".exe", ".dll")) and m.casefold() not in known)
    if missing:
        raise ValueError(f"The new engine has program files without a registered license notice: {', '.join(missing)}. {HELP}")


def check_linked(linked, members, registry):
    """linked: {program: [external repository, ...]} as build-next.ps1 read it from the link commands."""
    if not isinstance(linked, dict) or not linked:
        raise ValueError("new engine manifest: no linkedLibraries: rebuild the engine with the current build-next.ps1")
    built = {f.casefold() for f in registry["built"]}
    named = {}
    for entry in registry["libraries"]:
        named.setdefault(entry["repo"], set()).update(f.casefold() for f in entry["files"])
    general = set(registry["covered"]) | set(registry["toolchain"])
    problems = []
    for program, repos in sorted(linked.items()):
        if not isinstance(repos, list) or not repos or not all(isinstance(r, str) and r for r in repos):
            raise ValueError(f"new engine manifest: linkedLibraries has no repositories for {program}")
        problems.extend(f"{repo} in {program}" for repo in repos
                        if repo not in general and program.casefold() not in named.get(repo, ()))
    if problems:
        raise ValueError(f"The new engine links libraries without a registered license notice: {'; '.join(problems)}. {HELP}")
    # lib64/vulkan/libvulkan_lvp.dll is a copy of the recorded lib64/libvulkan_lvp.dll: compare file names
    recorded = {program.casefold().rsplit("/", 1)[-1] for program in linked}
    unread = sorted(m for m in members if m.casefold() in built and m.casefold().rsplit("/", 1)[-1] not in recorded)
    if unread:
        raise ValueError(f"new engine manifest: linkedLibraries does not have {', '.join(unread)}: "
                         "add the Bazel targets to $LinkedPrograms in build-next.ps1 and rebuild")


def check_notice(text, linked, registry):
    """notice.md as built still has the section of every "covered" repository that this engine links."""
    present = {heading.strip().rstrip("+") for heading in re.findall(r"(?m)^## ([^\r\n]+)", text)}
    used = {repo for repos in linked.values() for repo in repos}
    gone = sorted(repo for repo, heading in registry["covered"].items() if repo in used and heading.rstrip("+") not in present)
    if gone:
        raise ValueError(f"The new engine links {', '.join(gone)}, but its notice.md no longer has the section: "
                         f"move them from covered to libraries. {HELP}")


def check_engine(archive, members, manifest, registry):
    """archive: the built ZIP; members: {casefolded path: path} below emulator/; manifest: the build manifest."""
    check_programs(members.values(), registry)
    linked = manifest.get("linkedLibraries")
    check_linked(linked, members.values(), registry)
    if "notice.md" not in members:
        raise ValueError("new engine ZIP: notice.md is missing")
    with zipfile.ZipFile(archive) as z:
        check_notice(z.read("emulator/" + members["notice.md"]).decode("utf-8-sig"), linked, registry)
        changed = [f for f, digest in registry["prebuilt"].items() if f.casefold() in members
                   and hashlib.sha256(z.read("emulator/" + members[f.casefold()])).hexdigest() != digest]
    if changed:
        raise ValueError(f"The new engine has other builds of {', '.join(changed)}: check their notices, then update "
                         f"their SHA-256. {HELP}")


def render(original, engine, registry, texts=TEXTS):
    """The section to append to notice.md. original: its text as built; engine: the packaged engine directory."""
    if HEADING in original:
        raise ValueError("The new engine's notice.md already has the section on libraries not listed above")
    lines = [HEADING, "", "The AOSP build lists only modules that declare a license. This section adds the other libraries on the "
             "link commands of this engine, the prebuilt files in it, and licenses that the sections above leave out or name "
             "wrongly. The full license texts are at the end; libraries with the same text share one copy, and a text named "
             "after a source file is the notice in that file.", ""]
    order, by_digest = [], {}
    for entry in sorted(registry["libraries"], key=lambda e: e["name"].casefold()):
        files = [f for f in entry["files"] if (Path(engine) / f).is_file()]
        if not files:
            continue  # this engine does not have the library
        lines += [f"### {entry['name']}", "", "Files: " + ", ".join(f"`{f}`" for f in files) + ".", "",
                  f"License: {entry['license']}. Texts: " + ", ".join(entry["texts"]) + ".", "", f"Source: {entry['source']}", ""]
        if entry.get("note"):
            lines += [entry["note"], ""]
        for text, digest in entry["texts"].items():
            if digest not in by_digest:
                by_digest[digest] = []
                order.append(digest)
            if text not in by_digest[digest]:
                by_digest[digest].append(text)
    lines += ["### License texts", ""]
    for digest in order:  # one copy of a text several libraries share
        content = (Path(texts) / by_digest[digest][0]).read_bytes().decode("utf-8", "strict").replace("\r\n", "\n").strip("\n")
        fence = "```"
        while fence in content:
            fence += "`"
        lines += [f"#### {', '.join(by_digest[digest])}", "", fence + "text", content, fence, ""]
    return "\n".join(lines)
