import AppKit
import Darwin
import FinderSync
import Foundation
import SwiftUI
import UniformTypeIdentifiers

private let appName = "清除JPG HDR小工具"
private let isWorker = Bundle.main.bundleIdentifier == "local.mimi.ClearJPGHDR.Worker"
private let requests = FileManager.default.homeDirectoryForCurrentUser
    .appendingPathComponent("Library/Application Support/ClearJPGHDR/Requests", isDirectory: true)

private func prepareRequests() throws {
    try FileManager.default.createDirectory(at: requests, withIntermediateDirectories: true,
                                            attributes: [.posixPermissions: 0o700])
}

private func showAlert(_ title: String, _ text: String, style: NSAlert.Style = .warning) {
    let alert = NSAlert()
    alert.icon = Bundle.main.image(forResource: "AppIcon")
    alert.messageText = title
    if text.split(separator: "\n").count > 10 || text.count > 600 {
        let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 400, height: 240))
        scroll.hasVerticalScroller = true
        let view = NSTextView(frame: scroll.contentView.bounds)
        view.isEditable = false
        view.isVerticallyResizable = true
        view.isHorizontallyResizable = false
        view.autoresizingMask = .width
        view.textContainer?.widthTracksTextView = true
        view.font = .systemFont(ofSize: NSFont.systemFontSize)
        view.string = text
        scroll.documentView = view
        alert.accessoryView = scroll
    } else {
        alert.informativeText = text
    }
    alert.alertStyle = style
    alert.addButton(withTitle: "好")
    NSApp.activate(ignoringOtherApps: true)
    alert.runModal()
}

private struct ProcessingResult: Decodable {
    let title: String
    let message: String
    let failed: [[String]]
    var focal_lengths: [FocalLengthRow]?
    var stats_summary: String?
    var stats_details: String?
    var prime_estimate: String?

    static func error(_ error: Error) -> Self {
        Self(title: "处理失败", message: error.localizedDescription, failed: [[error.localizedDescription]])
    }
}

private final class ProgressStream {
    let counts = Progress(totalUnitCount: -1)
    private(set) var diagnostic = ""

    func read(_ handle: FileHandle) {
        var buffer = Data()
        while true {
            let chunk = handle.availableData
            if chunk.isEmpty { break }
            buffer.append(chunk)
            while let end = buffer.firstIndex(of: 10) {
                receive(String(decoding: buffer[..<end], as: UTF8.self))
                buffer.removeSubrange(...end)
            }
        }
        if !buffer.isEmpty { receive(String(decoding: buffer, as: UTF8.self)) }
    }

    private func receive(_ line: String) {
        let fields = line.split(separator: " ")
        if fields.count == 3, fields[0] == "PROGRESS",
           let done = Int64(fields[1]), let total = Int64(fields[2]), done >= 0, done <= total {
            if counts.totalUnitCount != total { counts.totalUnitCount = total }
            counts.completedUnitCount = done
        } else if diagnostic.count < 1500 {
            diagnostic += String((line + "\n").prefix(1500 - diagnostic.count))
        }
    }
}

private struct ProcessingView: View {
    let counts: Progress

    var body: some View {
        // Sampling keeps a large, fast batch from queuing one UI update per file.
        TimelineView(.periodic(from: .now, by: 0.1)) { _ in
            let total = counts.totalUnitCount
            let done = counts.completedUnitCount
            VStack(alignment: .leading, spacing: 10) {
                if total >= 0 {
                    Text("已处理 \(done) / \(total) 项").monospacedDigit()
                } else {
                    Text("正在扫描所选项目…")
                }
                if total > 0 && (total > 1 || done > 0) {
                    ProgressView(value: Double(done), total: Double(total))
                } else {
                    ProgressView()
                }
            }
            .progressViewStyle(.linear)
            .padding(20)
        }
    }
}

private struct SettingsPanel: View {
    @State var preferences: MenuPreferences
    @State private var extensionEnabled = FIFinderSyncController.isExtensionEnabled

    private func setting(_ key: WritableKeyPath<MenuPreferences, Bool>) -> Binding<Bool> {
        Binding(get: { preferences[keyPath: key] }, set: { value in
            var updated = preferences
            updated[keyPath: key] = value
            do {
                try updated.save(in: requests)
                preferences = updated
            } catch { showAlert("无法保存设置", error.localizedDescription) }
        })
    }

    var body: some View {
        Form {
            Section("右键菜单管理") {
                ForEach(PhotoAction.settingsActions, id: \.self) { action in
                    Toggle(action.title, isOn: setting(\.[action]))
                        .toggleStyle(.switch)
                        .accessibilityIdentifier(action.preferenceKey)
                }
                LabeledContent("Finder 扩展") {
                    Text(extensionEnabled ? "已启用" : "未启用")
                        .foregroundStyle(.secondary)
                    Button("管理扩展…") { FIFinderSyncController.showExtensionManagementInterface() }
                }
            }
            Section {
                ForEach(PhotoScope.allCases, id: \.self) { scope in
                    Toggle(scope.title, isOn: setting(\.[scope]))
                        .toggleStyle(.checkbox)
                        .accessibilityIdentifier(scope.preferenceKey)
                }
            } header: {
                Text("一级菜单显示的范围")
            } footer: {
                Text("未勾选的范围收在菜单末尾的「更多操作」中。")
            }
            Section {
                Toggle("保留原图备份", isOn: setting(\.backupEnabled))
                    .toggleStyle(.switch)
                    .accessibilityIdentifier("backupEnabled")
            } header: {
                Text("照片处理")
            } footer: {
                if preferences.backupEnabled {
                    Text("例如，照片.jpg 的原图保存在同一文件夹的 照片.jpg_original。已有同名备份时会停止处理这张照片。")
                }
            }
            Section("画质说明") {
                VStack(alignment: .leading, spacing: 8) {
                    Text("清除增益图不会降低 JPG 主图的清晰度或分辨率，但会移除原来的 HDR 高光效果。工具不会重新压缩主图。")
                    Text("实测三份样本，处理前后的主图压缩数据和解码后的每个像素都相同，EXIF 和已有的 ICC 色彩配置也保持一致。")
                    Text("去除机身序列号不会重新压缩 JPG 主图。照片的分辨率、清晰度和色彩保持不变，原有的 HDR 增益图和高光效果也会保留。")
                    Text("实测主图压缩数据和 HDR 增益图在处理前后逐字节一致。无法单独清除机身序列号时，工具会跳过该照片并保留原图。")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            }
        }
        .formStyle(.grouped)
        .onReceive(NotificationCenter.default.publisher(for: NSApplication.didBecomeActiveNotification)) { _ in
            extensionEnabled = FIFinderSyncController.isExtensionEnabled
        }
    }
}

final class HostDelegate: NSObject, NSApplicationDelegate {
    private var settingsWindow: NSWindow?
    private var progressWindow: NSPanel?
    private var statsWindow: FocalStatsWindow?

    func applicationDidFinishLaunching(_ notification: Notification) {
        do { try prepareRequests() }
        catch {
            showAlert("无法创建菜单请求目录", error.localizedDescription)
            NSApp.terminate(nil)
            return
        }
        guard isWorker else {
            showSettings()
            return
        }
        DispatchQueue.global(qos: .userInitiated).async {
            let results: [(PhotoAction?, ProcessingResult)]
            do { results = try self.processRequests() }
            catch { results = [(nil, .error(error))] }
            DispatchQueue.main.async {
                self.presentResults(results[...])
            }
        }
    }

    private func presentResults(_ results: ArraySlice<(PhotoAction?, ProcessingResult)>) {
        var remaining = results
        while let (action, result) = remaining.popFirst() {
            if action == .focalStats {
                statsWindow = FocalStatsWindow.show(rows: result.focal_lengths ?? [], summary: result.stats_summary ?? result.message,
                                                    details: result.stats_details ?? "", estimate: result.prime_estimate) { [weak self] in
                    self?.statsWindow = nil
                    self?.presentResults(remaining)
                }
                return
            }
            showAlert(result.title, result.message, style: result.failed.isEmpty ? .informational : .warning)
        }
        if settingsWindow == nil { NSApp.terminate(nil) }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !isWorker { showSettings() }
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { !isWorker }

    private func showProgress(_ counts: Progress, action: PhotoAction) {
        let panel = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 340, height: 84),
                            styleMask: [.titled, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.title = "正在" + action.title
        panel.contentView = NSHostingView(rootView: ProcessingView(counts: counts))
        panel.isReleasedWhenClosed = false
        panel.hidesOnDeactivate = false
        panel.level = .floating
        panel.center()
        panel.orderFrontRegardless()
        progressWindow = panel
    }

    private func showSettings() {
        if settingsWindow == nil {
            do {
                let panel = SettingsPanel(preferences: try MenuPreferences.load(in: requests))
                let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 510, height: 530),
                                      styleMask: [.titled, .closable, .miniaturizable, .resizable],
                                      backing: .buffered, defer: false)
                window.title = appName
                window.contentView = NSHostingView(rootView: panel)
                window.contentMinSize = NSSize(width: 440, height: 360)
                window.isReleasedWhenClosed = false
                window.center()
                settingsWindow = window

                NSApp.setActivationPolicy(.regular)
                let menu = NSMenu()
                let appItem = NSMenuItem()
                menu.addItem(appItem)
                let appMenu = NSMenu()
                appMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
                appMenu.addItem(withTitle: "退出" + appName, action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
                appItem.submenu = appMenu
                NSApp.mainMenu = menu
            } catch {
                showAlert("无法读取设置", error.localizedDescription)
                NSApp.terminate(nil)
                return
            }
        }
        NSApp.activate(ignoringOtherApps: true)
        settingsWindow?.makeKeyAndOrderFront(nil)
    }

    private func choosePhotos(for command: PhotoCommand) -> [String] {
        let panel = NSOpenPanel()
        panel.title = command.action.menuTitle
        if !command.acceptsFolders { panel.message = "选择要处理的 JPG 照片" }
        else if command.scope == .tree { panel.message = "选择文件夹（包含子文件夹）" }
        else if !command.acceptsFiles { panel.message = "选择文件夹（仅当前层）" }
        else { panel.message = "选择 JPG 照片或文件夹" }
        panel.prompt = "选择"
        panel.canChooseFiles = command.acceptsFiles
        panel.canChooseDirectories = command.acceptsFolders
        panel.allowsMultipleSelection = true
        panel.canCreateDirectories = false
        panel.resolvesAliases = false
        panel.allowedContentTypes = command.acceptsFiles ? [.jpeg] : [.folder]
        NSApp.activate(ignoringOtherApps: true)
        guard panel.runModal() == .OK else { return [] }
        return panel.urls.filter(\.isFileURL).map(\.path)
    }

    private func processRequests() throws -> [(PhotoAction?, ProcessingResult)] {
        let files = FileManager.default
        let lock = open(requests.appendingPathComponent(".worker.lock").path, O_CREAT | O_RDWR, 0o600)
        guard lock >= 0 else { throw failure("无法打开菜单请求目录。") }
        defer { close(lock) }
        func lockQueue() throws {
            guard flock(lock, LOCK_EX) == 0 else { throw failure("无法锁定处理队列。") }
        }

        let pending = try files.contentsOfDirectory(at: requests,
            includingPropertiesForKeys: [.isRegularFileKey, .isSymbolicLinkKey])
            .filter { ["json", "request", "pick"].contains($0.pathExtension) }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
        var results: [(PhotoAction?, ProcessingResult)] = []
        for request in pending {
            try lockQueue()
            defer { flock(lock, LOCK_UN) }
            // Another worker may have consumed this request while a picker was open.
            guard files.fileExists(atPath: request.path) else { continue }
            let command = PhotoCommand(requestURL: request)
            do {
                let attributes = try request.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey])
                guard attributes.isRegularFile == true, attributes.isSymbolicLink != true else { continue }
                let claimed = request.appendingPathExtension("processing")
                try files.moveItem(at: request, to: claimed)
                // These are our own one-use request records, never the selected photographs.
                defer { try? files.removeItem(at: claimed) }
                guard let command else { throw failure("无法识别菜单操作。") }
                var preferences = try MenuPreferences.load(in: requests)
                guard preferences[command.action] else { continue }
                let data = try Data(contentsOf: claimed)
                guard var paths = try JSONSerialization.jsonObject(with: data) as? [String] else {
                    throw failure("菜单请求格式无效。")
                }
                if request.pathExtension == "pick" {
                    guard paths.isEmpty else { throw failure("文件选择请求格式无效。") }
                    guard flock(lock, LOCK_UN) == 0 else { throw failure("无法解锁处理队列。") }
                    paths = DispatchQueue.main.sync { self.choosePhotos(for: command) }
                    guard !paths.isEmpty else { continue }
                    try lockQueue()
                    preferences = try MenuPreferences.load(in: requests)
                    guard preferences[command.action] else { continue }
                    try JSONEncoder().encode(paths).write(to: claimed)
                }
                guard !paths.isEmpty, paths.allSatisfy({ $0.hasPrefix("/") && !$0.contains("\0") }) else {
                    throw failure("菜单请求格式无效。")
                }
                if !command.acceptsFolders || !command.acceptsFiles {
                    for path in paths {
                        var directory: ObjCBool = false
                        if files.fileExists(atPath: path, isDirectory: &directory),
                           directory.boolValue != command.acceptsFolders {
                            throw failure("所选项目的类型已改变，请重新选择照片或文件夹。")
                        }
                    }
                }
                results.append((command.action, try process(claimed, command: command, backup: preferences.backupEnabled)))
            } catch { results.append((command?.action, .error(error))) }
        }
        return results
    }

    private func process(_ request: URL, command: PhotoCommand, backup: Bool) throws -> ProcessingResult {
        let hostURL = Bundle.main.bundleURL.deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        guard let script = Bundle(url: hostURL)?.url(forResource: "clear_hdr", withExtension: "py") else {
            throw failure("找不到照片处理程序。")
        }
        let process = Process()
        let python = hostURL.appendingPathComponent("Contents/Helpers/python3")
        guard FileManager.default.isExecutableFile(atPath: python.path) else {
            throw failure("App 内的 Python 不完整，请重新安装。")
        }
        process.executableURL = python
        let input = try FileHandle(forReadingFrom: request)
        defer { try? input.close() }
        process.standardInput = input
        process.arguments = ["-I", "-B", script.path] + command.engineArguments(backup: backup)
        let output = Pipe()
        let events = Pipe()
        process.standardOutput = output
        process.standardError = events
        let progress = ProgressStream()
        DispatchQueue.main.async { self.showProgress(progress.counts, action: command.action) }
        defer {
            DispatchQueue.main.async {
                self.progressWindow?.close()
                self.progressWindow = nil
            }
        }
        try process.run()
        let reader = DispatchGroup()
        DispatchQueue.global(qos: .userInitiated).async(group: reader) {
            progress.read(events.fileHandleForReading)
        }
        let data = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        reader.wait()
        if process.terminationReason == .exit,
           let result = try? JSONDecoder().decode(ProcessingResult.self, from: data),
           process.terminationStatus == (result.failed.isEmpty ? 0 : 1) {
            return result
        }
        let detail = (progress.diagnostic.isEmpty ? String(decoding: data.prefix(1500), as: UTF8.self)
                      : progress.diagnostic).trimmingCharacters(in: .whitespacesAndNewlines)
        throw failure(detail.isEmpty ? "照片处理程序未返回结果（退出码 \(process.terminationStatus)）。" : detail)
    }

    private func failure(_ message: String) -> NSError {
        NSError(domain: "ClearJPGHDR", code: 1, userInfo: [NSLocalizedDescriptionKey: message])
    }
}

@main
enum ClearHDRApplication {
    static func main() {
        let application = NSApplication.shared
        let delegate = HostDelegate()
        application.delegate = delegate
        application.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { application.run() }
    }
}
