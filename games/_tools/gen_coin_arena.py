"""Generate Unity YAML assets (.prefab, .unity) and .meta files for the coin-arena project.

Unity normally writes these files itself. We generate them so that GUIDs are
stable and the project can be reviewed and mutated as text before Unity ever
opens it. Re-run after adding scripts:  python games/_tools/gen_coin_arena.py
Unity may re-serialize the files on first import; that is expected.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GAME = ROOT / "coin-arena"
HIDDEN = ROOT / "coin-arena-hidden"
UNITY_VERSION = "2022.3.62f1"


def guid(rel: str) -> str:
    return hashlib.md5(("coin-arena:" + rel).encode()).hexdigest()


def meta_for(path: Path, base: Path) -> str:
    rel = path.relative_to(base).as_posix()
    g = guid(rel)
    if path.is_dir():
        return (f"fileFormatVersion: 2\nguid: {g}\nfolderAsset: yes\nDefaultImporter:\n"
                "  externalObjects: {}\n  userData: \n  assetBundleName: \n  assetBundleVariant: \n")
    ext = path.suffix
    if ext == ".cs":
        return (f"fileFormatVersion: 2\nguid: {g}\nMonoImporter:\n  externalObjects: {{}}\n  serializedVersion: 2\n"
                "  defaultReferences: []\n  executionOrder: 0\n  icon: {instanceID: 0}\n  userData: \n"
                "  assetBundleName: \n  assetBundleVariant: \n")
    if ext == ".asmdef":
        return (f"fileFormatVersion: 2\nguid: {g}\nAssemblyDefinitionImporter:\n  externalObjects: {{}}\n"
                "  userData: \n  assetBundleName: \n  assetBundleVariant: \n")
    if ext == ".prefab":
        return (f"fileFormatVersion: 2\nguid: {g}\nPrefabImporter:\n  externalObjects: {{}}\n"
                "  userData: \n  assetBundleName: \n  assetBundleVariant: \n")
    return (f"fileFormatVersion: 2\nguid: {g}\nDefaultImporter:\n  externalObjects: {{}}\n"
            "  userData: \n  assetBundleName: \n  assetBundleVariant: \n")


HEADER = "%YAML 1.1\n%TAG !u! tag:unity3d.com,2011:\n"


def game_object(fid: int, name: str, components: list[int]) -> str:
    comps = "".join(f"  - component: {{fileID: {c}}}\n" for c in components)
    return (f"--- !u!1 &{fid}\nGameObject:\n  m_ObjectHideFlags: 0\n  m_CorrespondingSourceObject: {{fileID: 0}}\n"
            "  m_PrefabInstance: {fileID: 0}\n  m_PrefabAsset: {fileID: 0}\n  serializedVersion: 6\n"
            f"  m_Component:\n{comps}  m_Layer: 0\n  m_Name: {name}\n  m_TagString: Untagged\n"
            "  m_Icon: {fileID: 0}\n  m_NavMeshLayer: 0\n  m_StaticEditorFlags: 0\n  m_IsActive: 1\n")


def transform(fid: int, go: int) -> str:
    return (f"--- !u!4 &{fid}\nTransform:\n  m_ObjectHideFlags: 0\n  m_CorrespondingSourceObject: {{fileID: 0}}\n"
            "  m_PrefabInstance: {fileID: 0}\n  m_PrefabAsset: {fileID: 0}\n"
            f"  m_GameObject: {{fileID: {go}}}\n  serializedVersion: 2\n"
            "  m_LocalRotation: {x: 0, y: 0, z: 0, w: 1}\n  m_LocalPosition: {x: 0, y: 0, z: 0}\n"
            "  m_LocalScale: {x: 1, y: 1, z: 1}\n  m_ConstrainProportionsScale: 0\n  m_Children: []\n"
            "  m_Father: {fileID: 0}\n  m_LocalEulerAnglesHint: {x: 0, y: 0, z: 0}\n")


def mono(fid: int, go: int, script_rel: str, fields: list[str]) -> str:
    body = "".join(f"  {f}\n" for f in fields)
    return (f"--- !u!114 &{fid}\nMonoBehaviour:\n  m_ObjectHideFlags: 0\n  m_CorrespondingSourceObject: {{fileID: 0}}\n"
            "  m_PrefabInstance: {fileID: 0}\n  m_PrefabAsset: {fileID: 0}\n"
            f"  m_GameObject: {{fileID: {go}}}\n  m_Enabled: 1\n  m_EditorHideFlags: 0\n"
            f"  m_Script: {{fileID: 11500000, guid: {guid(script_rel)}, type: 3}}\n"
            f"  m_Name: \n  m_EditorClassIdentifier: \n{body}")


S = "Assets/Scripts/"
# fileIDs are fixed so tasks and ground truth can refer to them.
PLAYER = dict(go=100100, tr=400100, ctrl=11400101, health=11400102)
COIN = dict(go=100200, tr=400200, coin=11400201)
ENEMY = dict(go=100300, tr=400300, enemy=11400301, health=11400302)
GM = dict(go=100400, tr=400400, gm=11400401)


def prefabs() -> dict[str, str]:
    player = HEADER + game_object(PLAYER["go"], "Player", [PLAYER["tr"], PLAYER["ctrl"], PLAYER["health"]]) \
        + transform(PLAYER["tr"], PLAYER["go"]) \
        + mono(PLAYER["ctrl"], PLAYER["go"], S + "PlayerController.cs",
               ["speed: 5", "attack: 10", "radius: 0.5", "attackRange: 1.5", "attackCooldown: 0.5", "useKeyboard: 1"]) \
        + mono(PLAYER["health"], PLAYER["go"], S + "Health.cs", ["maxHp: 100", "armor: 0"])
    coin = HEADER + game_object(COIN["go"], "Coin", [COIN["tr"], COIN["coin"]]) \
        + transform(COIN["tr"], COIN["go"]) \
        + mono(COIN["coin"], COIN["go"], S + "Coin.cs", ["value: 1", "radius: 0.3"])
    enemy = HEADER + game_object(ENEMY["go"], "Enemy", [ENEMY["tr"], ENEMY["enemy"], ENEMY["health"]]) \
        + transform(ENEMY["tr"], ENEMY["go"]) \
        + mono(ENEMY["enemy"], ENEMY["go"], S + "Enemy.cs",
               ["attack: 5", "speed: 2", "radius: 0.5", "attackCooldown: 1"]) \
        + mono(ENEMY["health"], ENEMY["go"], S + "Health.cs", ["maxHp: 30", "armor: 0"])
    return {"Assets/Prefabs/Player.prefab": player, "Assets/Prefabs/Coin.prefab": coin,
            "Assets/Prefabs/Enemy.prefab": enemy}


def scene() -> str:
    def ref(fid: int, prefab: str) -> str:
        return f"{{fileID: {fid}, guid: {guid(prefab)}, type: 3}}"

    fields = [
        "playerPrefab: " + ref(PLAYER["ctrl"], "Assets/Prefabs/Player.prefab"),
        "coinPrefab: " + ref(COIN["coin"], "Assets/Prefabs/Coin.prefab"),
        "enemyPrefab: " + ref(ENEMY["enemy"], "Assets/Prefabs/Enemy.prefab"),
        "targetScore: 3",
        "playerStart: {x: 0, y: 0}",
        "coinPositions:",
        "- {x: 2, y: 0}",
        "- {x: 0, y: 2}",
        "- {x: -2, y: 1}",
        "enemyPositions:",
        "- {x: 5, y: 5}",
        "tickSeconds: 0.1",
    ]
    return HEADER + game_object(GM["go"], "GameManager", [GM["tr"], GM["gm"]]) \
        + transform(GM["tr"], GM["go"]) + mono(GM["gm"], GM["go"], S + "GameManager.cs", fields)


def write_metas(base: Path) -> int:
    n = 0
    assets = base / "Assets"
    for p in sorted(assets.rglob("*")):
        if p.suffix == ".meta":
            continue
        m = p.with_name(p.name + ".meta")
        m.write_text(meta_for(p, base), newline="\n")
        n += 1
    m = assets.with_name("Assets.meta")
    return n


def main() -> None:
    for rel, text in prefabs().items():
        (GAME / rel).write_text(text, newline="\n")
    (GAME / "Assets/Scenes/Main.unity").write_text(scene(), newline="\n")
    (GAME / "Packages/manifest.json").write_text(
        '{\n  "dependencies": {\n    "com.unity.test-framework": "1.1.33",\n'
        '    "com.unity.modules.imgui": "1.0.0",\n    "com.unity.modules.jsonserialize": "1.0.0"\n  }\n}\n',
        newline="\n")
    (GAME / "ProjectSettings/ProjectVersion.txt").write_text(f"m_EditorVersion: {UNITY_VERSION}\n", newline="\n")
    n = write_metas(GAME) + write_metas(HIDDEN)
    print(f"wrote prefabs, scene and {n} meta files")


if __name__ == "__main__":
    main()
