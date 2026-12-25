#!/usr/bin/env python3
"""Materialize exact pinned Android native companion sources."""
import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

here = pathlib.Path(__file__).resolve().parent
lock = json.loads((here / "guest-companion-aosp-lock.json").read_text())
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--top", type=pathlib.Path, required=True)
p.add_argument("--overlay", type=pathlib.Path, required=True)
p.add_argument("--build-tools", type=pathlib.Path, required=True)
p.add_argument("--jobs", type=int, default=4)
p.add_argument("action", choices=("fetch", "merge", "product", "blueprint", "resolve", "leaf"))
p.add_argument("--missing", type=pathlib.Path)
a = p.parse_args()
top, overlay = a.top.resolve(), a.overlay.resolve()
overlay.mkdir(parents=True, exist_ok=True)
tools = a.build_tools.resolve()
if subprocess.check_output(["git", "-C", str(tools), "rev-parse", "HEAD"], text=True).strip() != "631dc9b3fae1a55bff2aa9f67bc546a09c3365fc":
    sys.exit("Unexpected Android source fetch helper revision")
sys.path.insert(0, str(tools / "scripts"))
import fetch_source as fetch
import lock as android_lock
native_deps = json.loads((here / "guest-companion-native-deps-lock.json").read_text())
if native_deps["android17_superproject"] != lock["android17_superproject"]:
    raise RuntimeError("Android17 native dependency pin mismatch")
locked_projects = lock["projects"] + native_deps["projects"]
projects = {x["id"]: x for x in locked_projects}
assert len(projects) == len(locked_projects)
supplements = {x["id"]: x for x in native_deps.get("supplements", [])}
assert len(supplements) == len(native_deps.get("supplements", []))
assert not (set(supplements) & set(projects))
for partial in supplements.values():
    owner = next((x for x in projects.values() if x["path"] == partial["path"]), None)
    if owner is None or any(owner[key] != partial[key] for key in ("path", "url", "commit")):
        raise RuntimeError("Partial source pin does not match selected project: "+partial["id"])
markers = overlay / ".sources"
markers.mkdir(exist_ok=True)
installed = top / ".modavd-companion-source-checks"
installed.mkdir(exist_ok=True)
clang = android_lock.detect_clang_versions(top)
rust = android_lock.detect_rust_versions(top)

def guard():
    if shutil.disk_usage(top).free < 12 * 1024**3:
        sys.exit("Less than 12 GiB free while materializing companion sources")

def marker_value(project):
    return hashlib.sha256(json.dumps(project, sort_keys=True).encode()).hexdigest()

def fetch_one(project):
    ident = project["id"]
    path = pathlib.PurePosixPath(project["path"])
    assert not path.is_absolute() and ".." not in path.parts
    assert re.fullmatch(r"[a-f0-9]{40}", project["commit"])
    assert project["url"].startswith("https://android.googlesource.com/")
    marker = markers / ident
    if marker.is_file() and marker.read_text().strip() == marker_value(project) and (overlay / path).is_dir():
        return
    guard()
    fetch.fetch_project(overlay, project, clang, rust)
    marker.write_text(marker_value(project) + "\n")

def merge_directory(source, dest):
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, dest)
        return
    for p in source.iterdir():
        q = dest / p.name
        if p.is_symlink():
            if q.is_symlink():
                if os.readlink(p) != os.readlink(q):
                    raise RuntimeError(f"Pinned source symlink conflict: {q}")
            elif q.exists():
                raise RuntimeError(f"Pinned source path conflict: {q}")
            else:
                os.replace(p,q)
        elif p.is_dir():
            if q.is_symlink() or (q.exists() and not q.is_dir()):
                raise RuntimeError(f"Pinned source directory conflict: {q}")
            merge_directory(p,q)
        elif q.exists():
            if not q.is_file() or q.is_symlink() or p.read_bytes()!=q.read_bytes():
                raise RuntimeError(f"Pinned source overlap conflict: {q}")
        else:
            os.replace(p,q)

def merge_one(project):
    ident=project["id"]
    mark=installed / ident
    if mark.is_file() and mark.read_text().strip() == marker_value(project):
        return
    source=overlay / project["path"]
    marker=markers / ident
    if not marker.is_file() or marker.read_text().strip()!=marker_value(project):
        raise RuntimeError(f"Source {ident} not verified")
    if not source.is_dir():
        raise RuntimeError(f"Source {ident} missing from overlay")
    guard()
    merge_directory(source,top/project["path"])
    if source.exists():
        shutil.rmtree(source)
    mark.write_text(marker_value(project)+"\n")

def fetch_supplement(partial):
    ident=partial["id"]
    root=overlay/".native-supplements"/ident
    marker=markers/ident
    if marker.is_file() and marker.read_text().strip()==marker_value(partial) and (root/partial["path"]).is_dir():
        return
    guard()
    fetch.fetch_project(root,partial,clang,rust)
    marker.write_text(marker_value(partial)+"\n")

def merge_supplement(partial):
    ident=partial["id"]
    mark=installed/ident
    if mark.is_file() and mark.read_text().strip()==marker_value(partial):
        return
    root=overlay/".native-supplements"/ident
    source=root/partial["path"]
    marker=markers/ident
    if not marker.is_file() or marker.read_text().strip()!=marker_value(partial) or not source.is_dir():
        raise RuntimeError("Supplemental pinned sources not verified: "+ident)
    guard()
    merge_directory(source,top/partial["path"])
    if root.exists():
        shutil.rmtree(root)
    mark.write_text(marker_value(partial)+"\n")
    print("Materialized precise partial-owner dependency:",ident,flush=True)

def materialize_product_makefiles():
    product_lock=json.loads((here/"guest-companion-product-lock.json").read_text())
    base=json.loads((here/"guest-hal-aosp-lock.json").read_text())
    if product_lock["android17_superproject"] != lock["android17_superproject"] or base["android17_superproject"]["commit"] != lock["android17_superproject"]:
        raise RuntimeError("Android17 source pin mismatch")
    all_projects={x["path"]:x for x in base["projects"]}
    for project in projects.values():
        old=all_projects.get(project["path"])
        if old and old["commit"] != project["commit"]:
            raise RuntimeError("Source revision conflict: "+project["path"])
        all_projects[project["path"]]=project
    files=set(product_lock["required_makefiles"])
    if a.missing:
        files.update(x.strip() for x in a.missing.read_text().splitlines() if x.strip())
    requests={}
    for name in sorted(files):
        path=pathlib.PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts or path.suffix != ".mk":
            raise RuntimeError("Unexpected product Makefile: "+name)
        if (top/path).is_file():
            continue
        owners=[x for x in all_projects if name.startswith(x+"/")]
        if not owners:
            raise RuntimeError("No pinned project owns product Makefile: "+name)
        owner=max(owners,key=len)
        requests.setdefault(owner,[]).append(name[len(owner)+1:])
    source_root=overlay/".product-inheritance"
    for owner,relpaths in requests.items():
        guard()
        project=all_projects[owner]
        exact={"path":owner,"url":project["url"],"commit":project["commit"],"patterns":["/"+x for x in relpaths]}
        fetch.fetch_project(source_root,exact,clang,rust)
        for rel in relpaths:
            source=source_root/owner/rel
            dest=top/owner/rel
            if not source.is_file():
                raise RuntimeError("Pinned product Makefile unavailable: "+str(dest))
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,dest)
        shutil.rmtree(source_root/owner)
    if not all((top/x).is_file() for x in files):
        raise RuntimeError("Product Makefile closure incomplete")
    print(f"Materialized {len(files)} exact product Makefiles",flush=True)

def materialize_sdk_inputs():
    sdk=projects["platform-sdk"]
    source_root=overlay.parent/"sdk-sources"
    dest=top/sdk["path"]
    mark=installed/"platform-sdk-native-inputs-v2"
    if mark.is_file() and mark.read_text().strip()==sdk["commit"]:
        return
    # These are inputs of the pinned SDK's root/current Blueprints and its
    # prebuilt_apis extension metadata. Leave unrelated historical jars out.
    patterns=[
        "/NOTICE", "/*/finalized-flags.txt",
        "/current/support-api.txt", "/current/androidx-api.txt",
        "/extensions/", "/*/*/android.jar", "/*/*/android-plus-updatable.jar",
        "/*/*/android.test.base.jar", "/*/*/android.test.mock.jar",
        "/*/*/android.test.runner.jar",
    ]
    current=(dest/"current/Android.bp").read_text()
    for name in re.findall(r'"([^"\n]+\.(?:jar|aar|txt|xml))"', current):
        path=pathlib.PurePosixPath(name)
        if path.is_absolute() or ".." in path.parts:
            raise RuntimeError("Unexpected pinned current SDK input: "+name)
        patterns.append("/current/"+name)
    # android_library resource directory from current/Android.bp.
    for value in re.findall(r'resource_dirs\s*:\s*\[([^\]]+)\]',current):
        for name in re.findall(r'"([^"\n]+)"',value):
            path=pathlib.PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts:
                raise RuntimeError("Unexpected pinned SDK resource directory: "+name)
            patterns.append("/current/"+name+"/")
    guard()
    exact={"path":sdk["path"],"url":sdk["url"],"commit":sdk["commit"],
           "patterns":sorted(set(patterns))}
    source=source_root/sdk["path"]
    cache_mark=source_root/".verified-sdk-inputs-v2"
    expected=marker_value(exact)
    if not (cache_mark.is_file() and cache_mark.read_text().strip()==expected and source.is_dir()):
        cache_mark.unlink(missing_ok=True)
        fetch.fetch_project(source_root,exact,clang,rust)
        if any(not list((source/"extensions").glob("*/"+scope+"/*.jar"))
               for scope in ("public","system","module-lib","system-server")):
            raise RuntimeError("Pinned SDK extension jars unavailable")
        cache_mark.write_text(expected+"\n")
    # Both trees reside under DIGITALIS_WORK. Hardlinks preserve a separate
    # source-only cache without duplicating the SDK payload on disk.
    staged=overlay/".sdk-inputs-install"
    if staged.exists():
        shutil.rmtree(staged)
    shutil.copytree(source,staged,copy_function=os.link,symlinks=True)
    merge_directory(staged,dest)
    if staged.exists():
        shutil.rmtree(staged)
    required=[dest/x/"finalized-flags.txt" for x in ("35","36","36.1","37.0","current")]
    if any(not f.is_file() for f in required):
        raise RuntimeError("Pinned finalized API flag data missing")
    mark.write_text(sdk["commit"]+"\n")
    print("Materialized pinned SDK native-graph inputs: "+", ".join(str(f.relative_to(dest)) for f in required),flush=True)

def materialize_missing_leaf_inputs():
    if not a.missing:
        p.error("leaf requires --missing")
    report=a.missing.read_text()
    missing=[line.removeprefix("missing input: ") for line in report.splitlines()
             if line.startswith("missing input: ")]
    count=re.search(r"^checked \d+ leaf inputs; (\d+) missing$",report,re.M)
    if count is None:
        count=re.search(r"^Ninja dry-run reported (\d+) missing inputs$",report,re.M)
    if not count or not missing or int(count[1])!=len(missing):
        raise RuntimeError("Invalid or empty selected Ninja leaf-input report")
    base=json.loads((here/"guest-hal-aosp-lock.json").read_text())
    if base["android17_superproject"]["commit"]!=lock["android17_superproject"]:
        raise RuntimeError("Android17 source pin mismatch")
    all_projects={x["path"]:x for x in base["projects"]}
    for project in projects.values():
        old=all_projects.get(project["path"])
        if old and old["commit"]!=project["commit"]:
            raise RuntimeError("Source revision conflict: "+project["path"])
        all_projects[project["path"]]=project
    requests={}
    for item in missing:
        path=pathlib.Path(item)
        if path.is_absolute():
            try: path=path.relative_to(top)
            except ValueError: raise RuntimeError("Not a locked source-tree input: "+item)
        name=path.as_posix()
        if ".." in path.parts or not re.fullmatch(r"[A-Za-z0-9_@.+/-]+",name):
            raise RuntimeError("Unexpected Ninja source input: "+item)
        if path.suffix.lower() in {".mid",".midi",".wav",".mp3",".ogg",".flac",".aac",".m4a",".opus"}:
            raise RuntimeError("Unexpected audio asset in native target dependency: "+item)
        owners=[x for x in all_projects if name.startswith(x+"/")]
        if not owners:
            raise RuntimeError("No pinned source owner for Ninja leaf input: "+item)
        owner=max(owners,key=len)
        requests.setdefault(owner,[]).append(name[len(owner)+1:])
    source_root=overlay/".native-leaf-inputs"
    for owner,paths in requests.items():
        guard()
        project=all_projects[owner]
        exact={"path":owner,"url":project["url"],"commit":project["commit"],
               "patterns":["/"+x for x in sorted(set(paths))]}
        fetch.fetch_project(source_root,exact,clang,rust)
        for rel in sorted(set(paths)):
            source=source_root/owner/rel
            dest=top/owner/rel
            if not source.is_file() or source.is_symlink():
                raise RuntimeError("Pinned Ninja leaf is not a regular source file: "+str(dest))
            if dest.exists() or dest.is_symlink() or not dest.parent.resolve().is_relative_to(top):
                raise RuntimeError("Ninja leaf materialization would replace or escape existing source: "+str(dest))
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(source,dest)
        shutil.rmtree(source_root/owner)
    print(f"Materialized {len(missing)} exact selected Ninja source leaf inputs",flush=True)

def materialize_blueprint_includes():
    materialize_sdk_inputs()
    # Match the pinned Blueprint parser's local build variable. The Soong
    # Finder, not the legacy subdirs property, discovers Android.bp files.
    base=json.loads((here/"guest-hal-aosp-lock.json").read_text())
    all_projects={x["path"]:x for x in base["projects"]}
    for project in projects.values():
        old=all_projects.get(project["path"])
        if old and old["commit"] != project["commit"]:
            raise RuntimeError("Source revision conflict: "+project["path"])
        all_projects[project["path"]]=project
    starting=[]
    for directory,dirs,files in os.walk(top):
        if ".out-dir" in files or ".find-ignore" in files:
            dirs[:]=[]
            continue
        dirs[:]=[d for d in dirs if d not in (".git",".repo","out") and not (pathlib.Path(directory)/d).is_symlink()]
        if "Android.bp" in files:
            starting.append(pathlib.Path(directory)/"Android.bp")
    seen=set()
    fetched=set()
    explicit=[]
    if a.missing:
        explicit=[x.strip() for x in a.missing.read_text().splitlines() if x.strip()]
    pending=starting
    needed=set(explicit)
    source_root=overlay/".blueprint-includes"
    # Includes can introduce further local build lists.
    for _ in range(12):
        while pending:
            file=pending.pop()
            rel=file.relative_to(top).as_posix()
            if rel in seen:
                continue
            seen.add(rel)
            content=re.sub(r"/\*.*?\*/","",file.read_text(errors="replace"),flags=re.S)
            content=re.sub(r"(?m)^\s*//.*$","",content)
            for match in re.finditer(r"(?ms)^\s*build\s*(?:\+?=)\s*\[(.*?)\]",content):
                for entry in re.findall(r'"([^"\n]+)"',match[1]):
                    if "/" in entry or not entry.endswith(".bp"):
                        continue
                    pattern=(file.parent.relative_to(top)/entry).as_posix()
                    found=list(top.glob(pattern))
                    if found:
                        pending.extend(x for x in found if x.is_file())
                    else:
                        needed.add(pattern)
        needed-=fetched
        if not needed:
            break
        requests={}
        for name in sorted(needed):
            path=pathlib.PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or path.suffix!=".bp" or any("*" in x for x in path.parts[:-1]):
                raise RuntimeError("Unexpected Blueprint include: "+name)
            owners=[x for x in all_projects if name.startswith(x+"/")]
            if not owners:
                raise RuntimeError("No pinned project owns Blueprint include: "+name)
            owner=max(owners,key=len)
            requests.setdefault(owner,[]).append((name,name[len(owner)+1:]))
        for owner,entries in requests.items():
            guard()
            project=all_projects[owner]
            exact={"path":owner,"url":project["url"],"commit":project["commit"],"patterns":["/"+rel for _,rel in entries]}
            fetch.fetch_project(source_root,exact,clang,rust)
            for original,rel in entries:
                matches=[x for x in (source_root/owner).glob(rel) if x.is_file()]
                if not matches:
                    raise RuntimeError("Pinned Blueprint include unavailable: "+original)
                for source in matches:
                    dst=top/owner/source.relative_to(source_root/owner)
                    dst.parent.mkdir(parents=True,exist_ok=True)
                    if dst.exists() and dst.read_bytes()!=source.read_bytes():
                        raise RuntimeError("Pinned Blueprint source conflict: "+str(dst))
                    if not dst.exists():
                        shutil.copy2(source,dst)
                    pending.append(dst)
                fetched.add(original)
            shutil.rmtree(source_root/owner)
        needed.clear()
    else:
        raise RuntimeError("Blueprint include recursion limit reached")
    print(f"Blueprint include closure: {len(seen)} files, {len(fetched)} added include patterns",flush=True)

initial = [x for x in projects.values() if x["initial"]]
if a.action == "leaf":
    materialize_missing_leaf_inputs()
elif a.action == "blueprint":
    materialize_blueprint_includes()
elif a.action == "product":
    materialize_product_makefiles()
elif a.action == "fetch":
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max(a.jobs,1),4)) as pool:
        list(pool.map(fetch_one,initial))
        list(pool.map(fetch_supplement,[x for x in supplements.values() if x["initial"]]))
    print("Pinned Android companion source overlay fetched.",flush=True)
elif a.action == "merge":
    for project in initial: merge_one(project)
    for partial in supplements.values():
        if partial["initial"]: merge_supplement(partial)
    print("Pinned Android companion source overlay materialized.",flush=True)
else:
    if not a.missing:
        p.error("resolve requires --missing")
    missing = [x.strip() for x in a.missing.read_text().splitlines() if x.strip()]
    new={}
    blocked=[]
    for module in missing:
        namespace, separator, name = module[2:].rpartition(":") if module.startswith("//") else ("", "", module)
        def matches(x):
            return (not separator or namespace == x["path"] or namespace.startswith(x["path"]+"/")) and any(re.search(pattern,name) for pattern in x["modules"])
        # Exact supplement matches take precedence over generic owner patterns.
        owners=[x for x in supplements.values() if matches(x)]
        if not owners:
            owners=[x for x in projects.values() if matches(x)]
        # No guessed repository fetch. The actual graph must name a module with
        # one known, not-yet-materialized pinned owner.
        candidates=[x for x in owners if not (installed / x["id"]).is_file()]
        if len(candidates)!=1:
            blocked.append((module,[x["id"] for x in owners]))
        else:
            new[candidates[0]["id"]]=candidates[0]
    if blocked or not new:
        for module, owners in blocked:
            print(f"Unresolved selected module {module}: pinned owners {owners}",file=sys.stderr)
        sys.exit("Cannot resolve all missing companion modules from the pinned source lock")
    for project in new.values():
        if project["id"] in supplements:
            fetch_supplement(project)
            merge_supplement(project)
        else:
            fetch_one(project)
            merge_one(project)
            print("Materialized selected graph dependency:",project["id"],flush=True)
