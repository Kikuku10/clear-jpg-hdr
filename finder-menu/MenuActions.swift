import Foundation

enum PhotoAction: String {
    case clearHDR = "clear-hdr"
    case focalStats = "focal-stats"
    case removeBodySerial = "remove-body-serial"

    static let settingsActions: [Self] = [.clearHDR, .focalStats, .removeBodySerial]
    static let menuActions: [Self] = [.focalStats, .clearHDR, .removeBodySerial]

    var title: String {
        switch self {
        case .clearHDR: return "清除 JPG HDR 增益图"
        case .focalStats: return "统计焦距"
        case .removeBodySerial: return "去除机身序列号"
        }
    }

    var menuTitle: String {
        switch self {
        case .clearHDR: return "移除 HDR 增益图"
        case .focalStats: return title
        case .removeBodySerial: return "移除机身序列号"
        }
    }

    var preferenceKey: String {
        switch self {
        case .clearHDR: return "menuEnabled"
        case .focalStats: return "focalStatsEnabled"
        case .removeBodySerial: return "removeBodySerialEnabled"
        }
    }

    var symbol: String {
        switch self {
        case .clearHDR: return "sun.max"
        case .focalStats: return "chart.bar"
        case .removeBodySerial: return "eye.slash"
        }
    }
}

enum PhotoScope: String, CaseIterable {
    case photos, folder, tree

    var title: String {
        switch self {
        case .photos: return "所选照片"
        case .folder: return "仅当前文件夹"
        case .tree: return "当前文件夹及子文件夹"
        }
    }

    var preferenceKey: String { "mainMenu." + rawValue }
}

struct PhotoCommand: Equatable {
    let action: PhotoAction
    let scope: PhotoScope?  // Older requests accept files and folders together, without recursion.

    init(_ action: PhotoAction, scope: PhotoScope?) {
        self.action = action
        self.scope = scope
    }

    var identifier: String {
        guard let scope else { return action.rawValue }
        let prefix = action == .focalStats ? "focal" : action.rawValue
        return prefix + "-" + scope.rawValue
    }

    var acceptsFiles: Bool { scope == nil || scope == .photos }
    var acceptsFolders: Bool { scope != .photos }

    init?(requestURL: URL) {
        let name = requestURL.deletingPathExtension()
        switch requestURL.pathExtension {
        case "json": self.init(.clearHDR, scope: nil); return
        case "pick":
            guard UUID(uuidString: name.deletingPathExtension().lastPathComponent) != nil else { return nil }
        case "request": break
        default: return nil
        }
        let id = name.pathExtension
        if let action = PhotoAction(rawValue: id) {
            self.init(action, scope: nil)
            return
        }
        for scope in PhotoScope.allCases {
            for action in PhotoAction.menuActions {
                let command = Self(action, scope: scope)
                if command.identifier == id { self = command; return }
            }
        }
        return nil
    }

    func engineArguments(backup: Bool) -> [String] {
        var arguments = ["--action", action.rawValue, "--stdin-paths", "--progress"]
        if let scope { arguments += ["--input-kind", scope == .photos ? "files" : "folders"] }
        if scope == .tree { arguments.append("--recursive") }
        if backup && action != .focalStats { arguments.append("--backup") }
        return arguments
    }
}

struct MenuPreferences {
    private var values: [String: Bool]

    init(_ stored: [String: Bool] = [:]) {
        values = stored
        values["backupEnabled"] = stored["backupEnabled"] ?? false
        let oldMenuEnabled = stored[PhotoAction.clearHDR.preferenceKey] ?? true
        for action in PhotoAction.settingsActions where stored[action.preferenceKey] == nil {
            values[action.preferenceKey] = oldMenuEnabled
        }
    }

    subscript(_ action: PhotoAction) -> Bool {
        get { values[action.preferenceKey] ?? true }
        set { values[action.preferenceKey] = newValue }
    }

    subscript(_ scope: PhotoScope) -> Bool {
        get { values[scope.preferenceKey] ?? (scope == .folder) }
        set { values[scope.preferenceKey] = newValue }
    }

    var backupEnabled: Bool {
        get { values["backupEnabled"] ?? false }
        set { values["backupEnabled"] = newValue }
    }

    static func load(in directory: URL) throws -> Self {
        let url = directory.appendingPathComponent("preferences.plist")
        do { return Self(try PropertyListDecoder().decode([String: Bool].self, from: Data(contentsOf: url))) }
        catch let error as NSError where error.domain == NSCocoaErrorDomain && error.code == NSFileReadNoSuchFileError {
            return Self()
        }
    }

    func save(in directory: URL) throws {
        try PropertyListEncoder().encode(values).write(to: directory.appendingPathComponent("preferences.plist"),
                                                      options: .atomic)
    }
}
