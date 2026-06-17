#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Minimally download HSSD-Hab assets for one scene:
    room_102344193

Target:
    hssd/hssd-hab
    scenes/102344193.scene_instance.json

This script downloads only the dependency closure needed for Habitat-Sim loading:
- hssd-hab.scene_dataset_config.json
- scenes/102344193.scene_instance.json
- semantics/hssd-hab_semantic_lexicon.json
- referenced stage_config + stage .glb
- referenced object_config + object .glb / collider .glb / receptacle meshes
- referenced articulated assets if the scene uses them

Usage:
    python download_room_102344193_min.py \
      --out ./room_102344193

Then use:
    --dataset ./room_102344193/hssd-hab/hssd-hab.scene_dataset_config.json
    --scene   ./room_102344193/hssd-hab/scenes/102344193.scene_instance.json
"""

import argparse
import json
import os
import posixpath
import re
from collections import deque
from pathlib import Path
from typing import Any, Iterable, Optional, Set, List

from huggingface_hub import HfApi, hf_hub_download


REPO_ID = "hssd/hssd-hab"
REPO_TYPE = "dataset"

SCENE_ID = "102344193"
SCENE_FILE = f"scenes/{SCENE_ID}.scene_instance.json"
DATASET_CONFIG = "hssd-hab.scene_dataset_config.json"
SEMANTIC_LEXICON = "semantics/hssd-hab_semantic_lexicon.json"

KNOWN_ASSET_SUFFIXES = (
    ".glb",
    ".gltf",
    ".bin",
    ".ply",
    ".urdf",
    ".json",
    ".csv",
)

CONFIG_SUFFIXES = (
    ".object_config.json",
    ".stage_config.json",
    ".ao_config.json",
    ".semantic_config.json",
    ".scene_instance.json",
)


def norm_path(s: str) -> str:
    s = str(s).replace("\\", "/").strip()
    s = re.sub(r"^\./", "", s)

    # Strip common local prefixes if a config accidentally stores full/relative dataset path.
    for marker in [
        "hssd-hab/",
        "data/scene_datasets/hssd-hab/",
        "scene_datasets/hssd-hab/",
    ]:
        if marker in s:
            s = s.split(marker, 1)[1]

    return posixpath.normpath(s)


def remove_config_suffix(name: str) -> str:
    base = posixpath.basename(name)
    for suf in CONFIG_SUFFIXES:
        if base.endswith(suf):
            return base[: -len(suf)]
    return posixpath.splitext(base)[0]


def iter_strings(x: Any) -> Iterable[str]:
    if isinstance(x, str):
        yield x
    elif isinstance(x, dict):
        for v in x.values():
            yield from iter_strings(v)
    elif isinstance(x, list):
        for v in x:
            yield from iter_strings(v)


def load_json(local_file: Path) -> Optional[Any]:
    try:
        with open(local_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


class HSSDMinDownloader:
    def __init__(self, out_root: Path, repo_id: str = REPO_ID):
        self.repo_id = repo_id
        self.local_dir = out_root / "hssd-hab"
        self.local_dir.mkdir(parents=True, exist_ok=True)

        print("[INFO] Listing repo files from HuggingFace...")
        api = HfApi()
        self.repo_files: Set[str] = set(
            api.list_repo_files(repo_id=repo_id, repo_type=REPO_TYPE)
        )
        self.downloaded: Set[str] = set()
        self.queue = deque()

    def add(self, repo_path: Optional[str], reason: str = ""):
        if not repo_path:
            return

        repo_path = norm_path(repo_path)

        if repo_path in self.downloaded:
            return

        if repo_path not in self.repo_files:
            return

        self.queue.append((repo_path, reason))

    def download_one(self, repo_path: str) -> Path:
        if repo_path not in self.downloaded:
            msg = f"[DL] {repo_path}"
            print(msg)

            hf_hub_download(
                repo_id=self.repo_id,
                repo_type=REPO_TYPE,
                filename=repo_path,
                local_dir=str(self.local_dir),
            )
            self.downloaded.add(repo_path)

        return self.local_dir / repo_path

    def resolve_direct_file(self, ref: str, current_repo_path: str) -> Optional[str]:
        """
        Resolve explicit file references like:
            xxx.glb
            ./xxx.glb
            ../xxx.glb
            objects/foo/bar.object_config.json
        """
        if not ref or "*" in ref:
            return None

        ref = norm_path(ref)

        if ref in {"", ".", "none", "None", "null"}:
            return None

        if ref.startswith("http://") or ref.startswith("https://"):
            return None

        # Exact repo path.
        if ref in self.repo_files:
            return ref

        # Relative to current JSON/config file.
        parent = posixpath.dirname(current_repo_path)
        rel = norm_path(posixpath.join(parent, ref))
        if rel in self.repo_files:
            return rel

        # For bare filenames, try to resolve within same folder first.
        if "/" not in ref:
            same_dir = norm_path(posixpath.join(parent, ref))
            if same_dir in self.repo_files:
                return same_dir

            hits = [p for p in self.repo_files if p.endswith("/" + ref)]
            if len(hits) == 1:
                return hits[0]

            # Prefer paths near the current config.
            if len(hits) > 1:
                near = [p for p in hits if posixpath.dirname(p) == parent]
                if len(near) == 1:
                    return near[0]

        return None

    def resolve_stage_config(self, handle: str) -> Optional[str]:
        h = norm_path(handle)
        name = remove_config_suffix(h)

        candidates = [
            h,
            h + ".stage_config.json",
            f"stages/{h}.stage_config.json",
            f"stages/{name}.stage_config.json",
        ]

        for c in candidates:
            c = norm_path(c)
            if c in self.repo_files:
                return c

        hits = [
            p for p in self.repo_files
            if p.startswith("stages/")
            and p.endswith(".stage_config.json")
            and remove_config_suffix(p) == name
        ]

        if len(hits) == 1:
            return hits[0]

        # Fallback: some handles are partial.
        hits = [
            p for p in self.repo_files
            if p.startswith("stages/")
            and p.endswith(".stage_config.json")
            and name in p
        ]

        if len(hits) == 1:
            return hits[0]

        return None

    def resolve_object_config(self, handle: str) -> Optional[str]:
        h = norm_path(handle)
        name = remove_config_suffix(h)

        candidates = [
            h,
            h + ".object_config.json",
            f"objects/{h}.object_config.json",
            f"objects/{name}/{name}.object_config.json",
            f"objects/decomposed/{name}/{name}.object_config.json",
        ]

        for c in candidates:
            c = norm_path(c)
            if c in self.repo_files:
                return c

        hits = [
            p for p in self.repo_files
            if p.startswith("objects/")
            and p.endswith(".object_config.json")
            and remove_config_suffix(p) == name
        ]

        if len(hits) == 1:
            return hits[0]

        hits = [
            p for p in self.repo_files
            if p.startswith("objects/")
            and p.endswith(".object_config.json")
            and name in p
        ]

        if len(hits) == 1:
            return hits[0]

        return None

    def resolve_articulated_config_or_urdf(self, handle: str) -> Optional[str]:
        h = norm_path(handle)
        name = remove_config_suffix(h)

        candidates = [
            h,
            h + ".ao_config.json",
            h + ".urdf",
            f"urdf/{h}/{h}.ao_config.json",
            f"urdf/{h}/{h}.urdf",
            f"urdf/{name}/{name}.ao_config.json",
            f"urdf/{name}/{name}.urdf",
        ]

        for c in candidates:
            c = norm_path(c)
            if c in self.repo_files:
                return c

        hits = [
            p for p in self.repo_files
            if p.startswith("urdf/")
            and (
                p.endswith(".ao_config.json")
                or p.endswith(".urdf")
            )
            and remove_config_suffix(p) == name
        ]

        if len(hits) == 1:
            return hits[0]

        hits = [
            p for p in self.repo_files
            if p.startswith("urdf/")
            and (
                p.endswith(".ao_config.json")
                or p.endswith(".urdf")
            )
            and name in p
        ]

        if len(hits) == 1:
            return hits[0]

        return None

    def process_scene_instance(self, data: Any):
        if not isinstance(data, dict):
            return

        stage = data.get("stage_instance", {})
        if isinstance(stage, dict):
            stage_handle = stage.get("template_name") or stage.get("template_handle")
            if stage_handle:
                self.add(
                    self.resolve_stage_config(stage_handle),
                    reason=f"stage template {stage_handle}",
                )

        for key in ["object_instances", "rigid_object_instances"]:
            arr = data.get(key, [])
            if isinstance(arr, list):
                for obj in arr:
                    if not isinstance(obj, dict):
                        continue
                    h = obj.get("template_name") or obj.get("template_handle")
                    if h:
                        self.add(
                            self.resolve_object_config(h),
                            reason=f"object template {h}",
                        )

        for key in ["articulated_object_instances"]:
            arr = data.get(key, [])
            if isinstance(arr, list):
                for obj in arr:
                    if not isinstance(obj, dict):
                        continue
                    h = obj.get("template_name") or obj.get("template_handle")
                    if h:
                        self.add(
                            self.resolve_articulated_config_or_urdf(h),
                            reason=f"articulated template {h}",
                        )

    def process_json_or_config(self, repo_path: str, local_path: Path):
        data = load_json(local_path)
        if data is None:
            return

        if repo_path.endswith(".scene_instance.json"):
            self.process_scene_instance(data)

        # Resolve explicit file paths appearing inside any config JSON.
        for s in iter_strings(data):
            ss = norm_path(s)

            # Do not expand wildcard dataset paths like objects/*.
            if "*" in ss:
                continue

            if ss.endswith(KNOWN_ASSET_SUFFIXES):
                dep = self.resolve_direct_file(ss, repo_path)
                if dep:
                    self.add(dep, reason=f"referenced by {repo_path}")

    def process_urdf(self, repo_path: str, local_path: Path):
        """
        Minimal URDF dependency parser: grab every quoted filename-like string.
        """
        try:
            text = local_path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return

        refs = re.findall(r'filename=["\']([^"\']+)["\']', text)
        refs += re.findall(r'<mesh\s+filename=["\']([^"\']+)["\']', text)

        for r in refs:
            dep = self.resolve_direct_file(r, repo_path)
            if dep:
                self.add(dep, reason=f"referenced by {repo_path}")

    def run(self):
        self.add(DATASET_CONFIG, reason="root dataset config")
        self.add(SCENE_FILE, reason="target scene")
        self.add(SEMANTIC_LEXICON, reason="semantic lexicon used by dataset config")

        while self.queue:
            repo_path, reason = self.queue.popleft()

            if repo_path in self.downloaded:
                continue

            local_path = self.download_one(repo_path)

            if repo_path.endswith(".json"):
                self.process_json_or_config(repo_path, local_path)
            elif repo_path.endswith(".urdf"):
                self.process_urdf(repo_path, local_path)

        print("\n[DONE]")
        print(f"Local dataset root: {self.local_dir}")
        print(f"Dataset config     : {self.local_dir / DATASET_CONFIG}")
        print(f"Scene instance     : {self.local_dir / SCENE_FILE}")
        print(f"Downloaded files   : {len(self.downloaded)}")

        manifest = self.local_dir / f"room_{SCENE_ID}_download_manifest.txt"
        manifest.write_text(
            "\n".join(sorted(self.downloaded)) + "\n",
            encoding="utf-8",
        )
        print(f"Manifest           : {manifest}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--out",
        type=str,
        default="./room_102344193",
        help="Output directory. Default: ./room_102344193",
    )
    args = parser.parse_args()

    out_root = Path(args.out).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    dl = HSSDMinDownloader(out_root)
    dl.run()


if __name__ == "__main__":
    main()
