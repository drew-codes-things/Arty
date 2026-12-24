import hashlib
import struct
import sys
import zlib
from pathlib import Path

FOLDER = Path(__file__).resolve().parent
TARGET = "Arty"
PROJECT_DIR = FOLDER / "Arty.xcodeproj"
SOURCES = [
    "Arty/AppParts.swift",
    "Arty/ArtyApp.swift",
    "Arty/ArtyBoxView.swift",
    "Arty/ArtyIntents.swift",
    "Arty/AudioOwner.swift",
    "Arty/CallController.swift",
    "Arty/CallView.swift",
    "Arty/Inbox.swift",
    "Arty/KeychainStore.swift",
    "Arty/LectureRecorder.swift",
    "Arty/Notifier.swift",
    "Arty/PageBridge.swift",
    "Arty/PageSchemeHandler.swift",
    "Arty/PhoneLinker.swift",
    "Arty/QRScannerView.swift",
    "Arty/RootView.swift",
    "Arty/ServerClient.swift",
    "Arty/ServerStore.swift",
    "Arty/SettingsView.swift",
    "Arty/SetupView.swift",
    "Arty/Speaker.swift",
    "Arty/SpeechListener.swift",
    "Arty/WebView.swift",
    "Arty/Logic/Announcements.swift",
    "Arty/Logic/AppPage.swift",
    "Arty/Logic/ArtyBoxRules.swift",
    "Arty/Logic/AudioUsers.swift",
    "Arty/Logic/BigNumber.swift",
    "Arty/Logic/CallLogic.swift",
    "Arty/Logic/IdentityProof.swift",
    "Arty/Logic/LectureState.swift",
    "Arty/Logic/PageRequest.swift",
    "Arty/Logic/PhoneLink.swift",
    "Arty/Logic/ServerAddress.swift",
    "Arty/Logic/SetupCode.swift",
]
PAGE_FILES = ["../ios/index.html", "../ios/app.css", "../ios/js", "../ios/fonts", "../ios/icons"]
RESOURCES = ["Arty/Assets.xcassets", *PAGE_FILES]
INFO_PLIST = "Arty/Info.plist"
CONFIG_FILE = "Config.xcconfig"
ICON_PATH = "Arty/Assets.xcassets/AppIcon.appiconset/icon-1024.png"
DEPLOYMENT_TARGET = "16.0"
FOLDER_SUFFIX = "/"
ICON_SIZE = 1024
ICON_BACKGROUND = (0x14, 0x1B, 0x2D)
ICON_MARK = (0xF2, 0xF5, 0xFA)
ICON_MARK_RADIUS = 300
ICON_HOLE_RADIUS = 150


def object_id(name):
    return hashlib.md5(name.encode("utf-8")).hexdigest()[:24].upper()


def quoted(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def file_type(path):
    suffix = Path(path).suffix or FOLDER_SUFFIX
    return {
        ".swift": "sourcecode.swift",
        ".plist": "text.plist.xml",
        ".xcassets": "folder.assetcatalog",
        ".xcconfig": "text.xcconfig",
        ".html": "text.html",
        ".css": "text.css",
        FOLDER_SUFFIX: "folder",
    }[suffix]


def settings_block(settings, indent):
    pad = "\t" * indent
    return "".join(f"{pad}{key} = {value};\n" for key, value in sorted(settings.items()))


def build_settings(configuration):
    project = {
        "ALWAYS_SEARCH_USER_PATHS": "NO",
        "CLANG_ENABLE_MODULES": "YES",
        "ENABLE_USER_SCRIPT_SANDBOXING": "YES",
        "IPHONEOS_DEPLOYMENT_TARGET": DEPLOYMENT_TARGET,
        "SDKROOT": "iphoneos",
        "SWIFT_VERSION": "5.0",
        "TARGETED_DEVICE_FAMILY": quoted("1"),
    }
    if configuration == "Debug":
        project.update({"DEBUG_INFORMATION_FORMAT": "dwarf", "ONLY_ACTIVE_ARCH": "YES", "SWIFT_OPTIMIZATION_LEVEL": quoted("-Onone")})
    else:
        project.update({"DEBUG_INFORMATION_FORMAT": quoted("dwarf-with-dsym"), "SWIFT_COMPILATION_MODE": "wholemodule", "VALIDATE_PRODUCT": "YES"})
    target = {
        "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon",
        "ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME": "AccentColor",
        "CODE_SIGN_STYLE": "Automatic",
        "GENERATE_INFOPLIST_FILE": "NO",
        "INFOPLIST_FILE": INFO_PLIST,
        "LD_RUNPATH_SEARCH_PATHS": quoted("$(inherited) @executable_path/Frameworks"),
        "PRODUCT_BUNDLE_IDENTIFIER": quoted("$(ARTY_BUNDLE_ID)"),
        "PRODUCT_NAME": quoted("$(TARGET_NAME)"),
    }
    return project, target


def configuration_entries(kind, configuration, settings, base_ref):
    ident = object_id(f"{kind}-{configuration}")
    base = f"\t\t\tbaseConfigurationReference = {base_ref};\n" if base_ref else ""
    text = (
        f"\t\t{ident} /* {configuration} */ = {{\n\t\t\tisa = XCBuildConfiguration;\n{base}"
        f"\t\t\tbuildSettings = {{\n{settings_block(settings, 4)}\t\t\t}};\n\t\t\tname = {configuration};\n\t\t}};\n"
    )
    return ident, text


def build_project_text():
    sources = SOURCES
    refs = {path: object_id("ref-" + path) for path in sources + RESOURCES + [INFO_PLIST, CONFIG_FILE]}
    product_ref = object_id("product")
    build_files = {path: object_id("build-" + path) for path in sources + RESOURCES}
    groups = {name: object_id("group-" + name) for name in ("root", "Arty", "Products")}
    sources_phase, resources_phase, frameworks_phase = (object_id(n) for n in ("phase-sources", "phase-resources", "phase-frameworks"))
    target_id, project_id = object_id("target"), object_id("project")
    project_list, target_list = object_id("list-project"), object_id("list-target")
    config_ref = refs[CONFIG_FILE]

    out = ["// !$*UTF8*$!\n{\n\tarchiveVersion = 1;\n\tclasses = {\n\t};\n\tobjectVersion = 56;\n\tobjects = {\n\n"]

    out.append("/* Begin PBXBuildFile section */\n")
    for path, ident in build_files.items():
        phase = "Sources" if path in sources else "Resources"
        out.append(f"\t\t{ident} /* {Path(path).name} in {phase} */ = {{isa = PBXBuildFile; fileRef = {refs[path]} /* {Path(path).name} */; }};\n")
    out.append("/* End PBXBuildFile section */\n\n/* Begin PBXFileReference section */\n")
    for path in sources + RESOURCES + [INFO_PLIST, CONFIG_FILE]:
        name = Path(path).name
        out.append(f"\t\t{refs[path]} /* {name} */ = {{isa = PBXFileReference; lastKnownFileType = {file_type(path)}; name = {quoted(name)}; path = {quoted(path)}; sourceTree = \"<group>\"; }};\n")
    out.append(f"\t\t{product_ref} /* {TARGET}.app */ = {{isa = PBXFileReference; explicitFileType = wrapper.application; includeInIndex = 0; path = {TARGET}.app; sourceTree = BUILT_PRODUCTS_DIR; }};\n")
    out.append("/* End PBXFileReference section */\n\n/* Begin PBXFrameworksBuildPhase section */\n")
    out.append(f"\t\t{frameworks_phase} /* Frameworks */ = {{\n\t\t\tisa = PBXFrameworksBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t}};\n")
    out.append("/* End PBXFrameworksBuildPhase section */\n\n/* Begin PBXGroup section */\n")
    top_children = [refs[CONFIG_FILE], refs[INFO_PLIST]] + [refs[p] for p in sources] + [refs[p] for p in RESOURCES]
    out.append(f"\t\t{groups['root']} = {{\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n\t\t\t\t{groups['Arty']} /* Arty */,\n\t\t\t\t{groups['Products']} /* Products */,\n\t\t\t);\n\t\t\tsourceTree = \"<group>\";\n\t\t}};\n")
    out.append(f"\t\t{groups['Arty']} /* Arty */ = {{\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n" + "".join(f"\t\t\t\t{child},\n" for child in top_children) + "\t\t\t);\n\t\t\tname = Arty;\n\t\t\tsourceTree = \"<group>\";\n\t\t};\n")
    out.append(f"\t\t{groups['Products']} /* Products */ = {{\n\t\t\tisa = PBXGroup;\n\t\t\tchildren = (\n\t\t\t\t{product_ref} /* {TARGET}.app */,\n\t\t\t);\n\t\t\tname = Products;\n\t\t\tsourceTree = \"<group>\";\n\t\t}};\n")
    out.append("/* End PBXGroup section */\n\n/* Begin PBXNativeTarget section */\n")
    out.append(
        f"\t\t{target_id} /* {TARGET} */ = {{\n\t\t\tisa = PBXNativeTarget;\n\t\t\tbuildConfigurationList = {target_list};\n"
        f"\t\t\tbuildPhases = (\n\t\t\t\t{sources_phase} /* Sources */,\n\t\t\t\t{frameworks_phase} /* Frameworks */,\n\t\t\t\t{resources_phase} /* Resources */,\n\t\t\t);\n"
        f"\t\t\tbuildRules = (\n\t\t\t);\n\t\t\tdependencies = (\n\t\t\t);\n\t\t\tname = {TARGET};\n\t\t\tproductName = {TARGET};\n"
        f"\t\t\tproductReference = {product_ref} /* {TARGET}.app */;\n\t\t\tproductType = \"com.apple.product-type.application\";\n\t\t}};\n"
    )
    out.append("/* End PBXNativeTarget section */\n\n/* Begin PBXProject section */\n")
    out.append(
        f"\t\t{project_id} /* Project object */ = {{\n\t\t\tisa = PBXProject;\n\t\t\tattributes = {{\n\t\t\t\tBuildIndependentTargetsInParallel = 1;\n"
        f"\t\t\t\tLastSwiftUpdateCheck = 1500;\n\t\t\t\tLastUpgradeCheck = 1500;\n\t\t\t}};\n\t\t\tbuildConfigurationList = {project_list};\n"
        f"\t\t\tcompatibilityVersion = \"Xcode 14.0\";\n\t\t\tdevelopmentRegion = en;\n\t\t\thasScannedForEncodings = 0;\n\t\t\tknownRegions = (\n\t\t\t\ten,\n\t\t\t\tBase,\n\t\t\t);\n"
        f"\t\t\tmainGroup = {groups['root']};\n\t\t\tproductRefGroup = {groups['Products']} /* Products */;\n\t\t\tprojectDirPath = \"\";\n\t\t\tprojectRoot = \"\";\n"
        f"\t\t\ttargets = (\n\t\t\t\t{target_id} /* {TARGET} */,\n\t\t\t);\n\t\t}};\n"
    )
    out.append("/* End PBXProject section */\n\n/* Begin PBXResourcesBuildPhase section */\n")
    out.append(f"\t\t{resources_phase} /* Resources */ = {{\n\t\t\tisa = PBXResourcesBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n" + "".join(f"\t\t\t\t{build_files[p]},\n" for p in RESOURCES) + "\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t};\n")
    out.append("/* End PBXResourcesBuildPhase section */\n\n/* Begin PBXSourcesBuildPhase section */\n")
    out.append(f"\t\t{sources_phase} /* Sources */ = {{\n\t\t\tisa = PBXSourcesBuildPhase;\n\t\t\tbuildActionMask = 2147483647;\n\t\t\tfiles = (\n" + "".join(f"\t\t\t\t{build_files[p]},\n" for p in sources) + "\t\t\t);\n\t\t\trunOnlyForDeploymentPostprocessing = 0;\n\t\t};\n")
    out.append("/* End PBXSourcesBuildPhase section */\n\n/* Begin XCBuildConfiguration section */\n")
    project_ids, target_ids = [], []
    for configuration in ("Debug", "Release"):
        project_settings, target_settings = build_settings(configuration)
        ident, text = configuration_entries("project", configuration, project_settings, config_ref)
        project_ids.append((ident, configuration))
        out.append(text)
        ident, text = configuration_entries("target", configuration, target_settings, None)
        target_ids.append((ident, configuration))
        out.append(text)
    out.append("/* End XCBuildConfiguration section */\n\n/* Begin XCConfigurationList section */\n")
    for list_id, label, entries in ((project_list, "PBXProject", project_ids), (target_list, "PBXNativeTarget", target_ids)):
        out.append(
            f"\t\t{list_id} /* Build configuration list for {label} */ = {{\n\t\t\tisa = XCConfigurationList;\n\t\t\tbuildConfigurations = (\n"
            + "".join(f"\t\t\t\t{ident} /* {name} */,\n" for ident, name in entries)
            + "\t\t\t);\n\t\t\tdefaultConfigurationIsVisible = 0;\n\t\t\tdefaultConfigurationName = Release;\n\t\t};\n"
        )
    out.append(f"/* End XCConfigurationList section */\n\t}};\n\trootObject = {project_id} /* Project object */;\n}}\n")
    return "".join(out), target_id, product_ref


def scheme_text(target_id):
    reference = (
        f'<BuildableReference BuildableIdentifier = "primary" BlueprintIdentifier = "{target_id}" '
        f'BuildableName = "{TARGET}.app" BlueprintName = "{TARGET}" ReferencedContainer = "container:{TARGET}.xcodeproj"></BuildableReference>'
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n<Scheme LastUpgradeVersion = "1500" version = "1.7">\n'
        '   <BuildAction parallelizeBuildables = "YES" buildImplicitDependencies = "YES">\n'
        '      <BuildActionEntries>\n         <BuildActionEntry buildForTesting = "NO" buildForRunning = "YES" buildForProfiling = "YES" buildForArchiving = "YES" buildForAnalyzing = "YES">\n'
        f"            {reference}\n         </BuildActionEntry>\n      </BuildActionEntries>\n   </BuildAction>\n"
        '   <LaunchAction buildConfiguration = "Debug" selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle = "0" useCustomWorkingDirectory = "NO" ignoresPersistentStateOnLaunch = "NO" debugDocumentVersioning = "YES" debugServiceExtension = "internal" allowLocationSimulation = "YES">\n'
        f"      <BuildableProductRunnable runnableDebuggingMode = \"0\">\n         {reference}\n      </BuildableProductRunnable>\n   </LaunchAction>\n"
        '   <ArchiveAction buildConfiguration = "Release" revealArchiveInOrganizer = "YES"></ArchiveAction>\n</Scheme>\n'
    )


def png_chunk(kind, data):
    body = kind + data
    return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def icon_bytes():
    centre = ICON_SIZE / 2
    outer, inner = ICON_MARK_RADIUS ** 2, ICON_HOLE_RADIUS ** 2
    rows = []
    for y in range(ICON_SIZE):
        row = bytearray([0])
        for x in range(ICON_SIZE):
            distance = (x - centre) ** 2 + (y - centre) ** 2
            row.extend(ICON_MARK if inner <= distance <= outer else ICON_BACKGROUND)
        rows.append(bytes(row))
    header = struct.pack(">IIBBBBB", ICON_SIZE, ICON_SIZE, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", header) + png_chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + png_chunk(b"IEND", b"")


def write_all(folder=FOLDER):
    text, target_id, _ = build_project_text()
    project_dir = folder / f"{TARGET}.xcodeproj"
    scheme_dir = project_dir / "xcshareddata" / "xcschemes"
    scheme_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "project.pbxproj").write_text(text, encoding="utf-8")
    (scheme_dir / f"{TARGET}.xcscheme").write_text(scheme_text(target_id), encoding="utf-8")
    icon = folder / ICON_PATH
    icon.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(icon_bytes())
    return project_dir


if __name__ == "__main__":
    print(write_all(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else FOLDER))
