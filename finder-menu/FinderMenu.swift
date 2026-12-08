import AppKit
import Darwin
import FinderSync

@objc(FinderMenu)
final class FinderMenu: FIFinderSync {
    private enum Target {
        case paths([URL])
        case finderWindow(FinderWindowTarget)
        case picker
    }

    private var nextTag = 0
    private var pendingSelections: [Int: (PhotoCommand, Target)] = [:]

    // Sandbox home APIs return the extension container, not the account's home.
    private var requestsDirectory: URL? {
        guard let home = getpwuid(getuid())?.pointee.pw_dir else { return nil }
        return URL(fileURLWithPath: String(cString: home), isDirectory: true)
            .appendingPathComponent("Library/Application Support/ClearJPGHDR/Requests", isDirectory: true)
    }

    override init() {
        super.init()
        let center = NSWorkspace.shared.notificationCenter
        for name in [NSWorkspace.didMountNotification, NSWorkspace.didUnmountNotification, NSWorkspace.didRenameVolumeNotification] {
            center.addObserver(self, selector: #selector(updateVolumes(_:)), name: name, object: nil)
        }
        updateVolumes()
    }

    @objc private func updateVolumes(_ notification: Notification? = nil) {
        let volumes = FileManager.default.mountedVolumeURLs(includingResourceValuesForKeys: nil,
                                                            options: .skipHiddenVolumes) ?? []
        FIFinderSyncController.default().directoryURLs = Set(volumes + [URL(fileURLWithPath: "/", isDirectory: true)])
    }

    override var toolbarItemName: String { "JPG 照片工具" }
    override var toolbarItemToolTip: String { "清除 HDR、统计焦距或去除机身序列号" }
    override var toolbarItemImage: NSImage {
        NSImage(systemSymbolName: "photo.on.rectangle.angled", accessibilityDescription: toolbarItemName)
            ?? NSImage(named: NSImage.multipleDocumentsName)!
    }

    private func isFolder(_ url: URL) -> Bool {
        url.hasDirectoryPath || (try? url.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true
    }

    override func menu(for menuKind: FIMenuKind) -> NSMenu? {
        guard let directory = requestsDirectory, let preferences = try? MenuPreferences.load(in: directory) else { return nil }
        guard [.contextualMenuForItems, .contextualMenuForContainer, .toolbarItemMenu].contains(menuKind) else { return nil }

        let controller = FIFinderSyncController.default()
        let toolbar = menuKind == .toolbarItemMenu
        let background = menuKind == .contextualMenuForContainer
        let selection = background ? [] : (controller.selectedItemURLs() ?? [])
        let folders = selection.filter { $0.isFileURL && isFolder($0) }
        let photos = selection.filter {
            $0.isFileURL && ["jpg", "jpeg"].contains($0.pathExtension.lowercased()) && !isFolder($0)
        }
        if !toolbar && !background && folders.isEmpty && photos.isEmpty { return nil }
        let actions = PhotoAction.menuActions.filter { preferences[$0] }
        guard !actions.isEmpty else { return nil }

        let window = toolbar ? FinderWindowTarget.capture().map(Target.finderWindow) : nil
        var currentFolder: Target? = window
        if toolbar || background, let url = controller.targetedURL(), url.isFileURL, isFolder(url),
           !folders.contains(where: { $0.standardizedFileURL.path == url.standardizedFileURL.path }) {
            currentFolder = .paths([url])
        }
        let menu = NSMenu(title: "")
        let moreMenu = NSMenu(title: "更多操作")
        if toolbar {
            menu.autoenablesItems = false
            moreMenu.autoenablesItems = false
        }
        pendingSelections.removeAll()
        func addGroup(_ scope: PhotoScope, _ title: String, _ target: Target) {
            let destination = preferences[scope] ? menu : moreMenu
            if toolbar {
                let heading: NSMenuItem
                if #available(macOS 14, *) {
                    heading = .sectionHeader(title: title)
                } else {
                    heading = NSMenuItem(title: title, action: nil, keyEquivalent: "")
                }
                // Finder rebuilds extension menus and may lose the native section-header style.
                heading.isEnabled = false
                destination.addItem(heading)
            }
            for action in actions {
                let label = toolbar ? action.menuTitle : action.menuTitle + "（" + title + "）"
                let item = NSMenuItem(title: label, action: #selector(processSelection(_:)), keyEquivalent: "")
                item.target = self
                // FinderSync preserves tags, but not representedObject.
                nextTag += 1
                pendingSelections[nextTag] = (PhotoCommand(action, scope: scope), target)
                item.tag = nextTag
                item.image = NSImage(systemSymbolName: action.symbol, accessibilityDescription: nil)
                destination.addItem(item)
            }
        }

        if !photos.isEmpty {
            addGroup(.photos, "所选照片", .paths(photos))
        } else if toolbar {
            // FinderSync can hide the selection in iCloud. Query the clicked window's selection
            // for this group only; if it is unavailable the picker permits only JPEG files.
            let target: Target = selection.isEmpty ? window ?? .picker : .picker
            addGroup(.photos, "所选照片", target)
        }

        if toolbar || background {
            if let target = currentFolder ?? (toolbar ? .picker : nil) {
                addGroup(.folder, "仅当前文件夹", target)
                addGroup(.tree, "当前文件夹及子文件夹", target)
            }
        } else {
            let roots = folders.isEmpty
                ? Set(photos.map { $0.deletingLastPathComponent() }).sorted { $0.path < $1.path } : folders
            let label = folders.isEmpty ? "所在文件夹" : "所选文件夹"
            addGroup(.folder, "仅" + label, .paths(roots))
            addGroup(.tree, label + "及子文件夹", .paths(roots))
        }
        if !moreMenu.items.isEmpty {
            let more = NSMenuItem(title: moreMenu.title, action: nil, keyEquivalent: "")
            more.submenu = moreMenu
            menu.addItem(more)
        }
        return menu.items.isEmpty ? nil : menu
    }

    @objc private func processSelection(_ sender: NSMenuItem) {
        guard let (command, target) = pendingSelections.removeValue(forKey: sender.tag) else {
            showFailure("无法读取本次选择，请重新右键选择图片或文件夹。")
            return
        }
        switch target {
        case .paths(let urls): enqueue(command, urls: urls)
        case .picker: enqueue(command, urls: [])
        case .finderWindow(let window):
            // Finder must be free to answer the event. Resolve before entering the worker queue.
            DispatchQueue.global(qos: .userInitiated).async {
                let result = window.resolve(selectedPhotos: command.scope == .photos)
                DispatchQueue.main.async {
                    switch result {
                    case .paths(let urls): self.enqueue(command, urls: urls)
                    case .unavailable: self.enqueue(command, urls: [])
                    case .needsAnotherClick:
                        self.showMessage("已允许读取 Finder 文件夹", "请在目标文件夹再次点「JPG 照片工具」并选择操作。", style: .informational)
                    }
                }
            }
        }
    }

    private func enqueue(_ command: PhotoCommand, urls: [URL]) {
        guard let requestsURL = requestsDirectory else {
            showFailure("找不到当前用户的主目录。")
            return
        }
        guard (try? MenuPreferences.load(in: requestsURL))?[command.action] == true else { return }
        // Old workers only accept .json and cannot misinterpret a new action as clear-hdr.
        let requestURL = requestsURL.appendingPathComponent(UUID().uuidString + "." + command.identifier)
            .appendingPathExtension(urls.isEmpty ? "pick" : "request")
        let pendingURL = requestURL.appendingPathExtension("pending")
        do {
            try FileManager.default.createDirectory(at: requestsURL, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            let data = try JSONSerialization.data(withJSONObject: urls.map { $0.path })
            try data.write(to: pendingURL, options: .withoutOverwriting)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: pendingURL.path)
            try FileManager.default.moveItem(at: pendingURL, to: requestURL)
        } catch {
            try? FileManager.default.removeItem(at: pendingURL)
            showFailure("无法写入处理请求。请先打开「清除JPG HDR小工具」，然后重试。\n" + error.localizedDescription)
            return
        }
        let hostURL = Bundle.main.bundleURL
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
        // NSWorkspace ignores launch arguments from sandboxed callers.
        let workerURL = hostURL.appendingPathComponent("Contents/Helpers/ClearJPGHDRWorker.app", isDirectory: true)
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = false
        configuration.addsToRecentItems = false
        configuration.createsNewApplicationInstance = true
        NSWorkspace.shared.openApplication(at: workerURL, configuration: configuration) { _, error in
            if let error = error {
                try? FileManager.default.removeItem(at: requestURL)
                self.showFailure("无法启动照片处理程序。\n" + error.localizedDescription)
            }
        }
    }

    private func showFailure(_ message: String) {
        showMessage("无法处理所选项目", message, style: .warning)
    }

    private func showMessage(_ title: String, _ message: String, style: NSAlert.Style) {
        DispatchQueue.main.async {
            let alert = NSAlert()
            alert.alertStyle = style
            alert.messageText = title
            alert.informativeText = message
            alert.addButton(withTitle: "好")
            alert.window.level = .modalPanel
            alert.window.orderFrontRegardless()
            alert.runModal()
        }
    }
}
