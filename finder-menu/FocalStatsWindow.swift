import AppKit
import ImageIO
import SwiftUI

struct FocalLengthRow: Decodable, Identifiable {
    let mm: Double
    let count: Int
    var sample_path: String?
    var photo_paths: [String]?
    var id: Double { mm }
    var paths: [String] {
        if let photo_paths, !photo_paths.isEmpty { return photo_paths }
        return sample_path.map { [$0] } ?? []
    }
    // All shares have the same denominator. A separate key gives this header its own sort indicator.
    var shareOrder: Int { count }
}

private actor FocalImages {
    private let cache = NSCache<NSString, CGImage>()

    init() {
        cache.totalCostLimit = 4 * 1024 * 1024
    }

    func thumbnail(at path: String) -> CGImage? {
        guard !Task.isCancelled else { return nil }
        if let image = cache.object(forKey: path as NSString) { return image }
        guard let image = decode(path, maxPixels: 96, fromMainImage: false) else { return nil }
        cache.setObject(image, forKey: path as NSString, cost: image.bytesPerRow * image.height)
        return image
    }

    func decode(_ path: String, maxPixels: Int, fromMainImage: Bool) -> CGImage? {
        guard !Task.isCancelled else { return nil }
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath: path) as CFURL,
                [kCGImageSourceShouldCache: false] as CFDictionary) else { return nil }
        let mode = fromMainImage ? kCGImageSourceCreateThumbnailFromImageAlways : kCGImageSourceCreateThumbnailFromImageIfAbsent
        return CGImageSourceCreateThumbnailAtIndex(source, 0, [
            mode: true, kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixels, kCGImageSourceShouldCacheImmediately: true
        ] as CFDictionary)
    }
}

private struct FocalThumbnail: View {
    let path: String?
    let cache: FocalImages
    @State private var loaded: (path: String, image: CGImage)?

    var body: some View {
        ZStack {
            if let loaded, loaded.path == path {
                Image(decorative: loaded.image, scale: 1)
                    .resizable().aspectRatio(contentMode: .fit)
            } else {
                Image(systemName: "photo").foregroundStyle(.secondary)
            }
        }
        .frame(width: 44, height: 32)
        .contentShape(Rectangle())
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(loaded != nil && loaded?.path == path ? "代表照片" : "暂无预览")
        .task(id: path) {
            loaded = nil
            if let path, let image = await cache.thumbnail(at: path), !Task.isCancelled {
                loaded = (path, image)
            }
        }
    }
}

private struct FocalPhoto {
    let path: String
    let mm: Double
}

private struct FocalPhotoView: View {
    let photos: [FocalPhoto]
    let maxPixels: Int
    @State var index: Int
    let images = FocalImages()
    @State private var loaded: (path: String, image: CGImage?)?

    var body: some View {
        let photo = photos[index]
        let name = URL(fileURLWithPath: photo.path).lastPathComponent
        VStack(spacing: 0) {
            ZStack {
                if let loaded, loaded.path == photo.path {
                    if let image = loaded.image {
                        Image(decorative: image, scale: 1)
                            .resizable().aspectRatio(contentMode: .fit).accessibilityLabel(name)
                    } else {
                        Text("无法读取照片，文件可能已移动或删除。").foregroundStyle(.secondary)
                    }
                } else {
                    ProgressView().controlSize(.small).accessibilityLabel("正在读取照片")
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(Color(nsColor: .underPageBackgroundColor))
            Divider()
            HStack(spacing: 12) {
                Button("上一张") { index = max(0, index - 1) }
                    .disabled(index == 0).keyboardShortcut(.leftArrow, modifiers: [])
                VStack(spacing: 2) {
                    Text(name).lineLimit(1).truncationMode(.middle).help(name)
                    Text(photo.mm.formatted(.number.grouping(.never).precision(.significantDigits(1...15)))
                         + " mm · \(index + 1) / \(photos.count)")
                        .font(.callout).monospacedDigit().foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity)
                Button("下一张") { index = min(photos.count - 1, index + 1) }
                    .disabled(index == photos.count - 1).keyboardShortcut(.rightArrow, modifiers: [])
            }
            .padding(12)
        }
        .task(id: photo.path) {
            loaded = nil
            let image = await images.decode(photo.path, maxPixels: maxPixels, fromMainImage: true)
            if !Task.isCancelled { loaded = (photo.path, image) }
        }
    }
}

private final class FocalPhotoWindow: NSWindow {
    override func cancelOperation(_ sender: Any?) { performClose(sender) }

    override func close() {
        let stats = parent
        stats?.removeChildWindow(self)
        super.close()
        contentView = nil
        stats?.makeKeyAndOrderFront(nil)
    }
}

private struct FocalStatsView: View {
    let rows: [FocalLengthRow]
    let total: Int
    let summary: String
    let details: String
    let estimate: String?
    let close: () -> Void
    let openPhotos: ([FocalPhoto], Int) -> Void
    let thumbnails = FocalImages()

    @State private var sortOrder = [KeyPathComparator(\FocalLengthRow.shareOrder, order: .reverse)]

    var body: some View {
        let ordered = rows.sorted(using: sortOrder + [KeyPathComparator(\FocalLengthRow.mm)])
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                if let icon = Bundle.main.image(forResource: "AppIcon") {
                    Image(nsImage: icon)
                        .resizable().interpolation(.high).aspectRatio(contentMode: .fit)
                        .frame(width: 48, height: 48)
                        .accessibilityLabel("清除JPG HDR小工具")
                }
                Text(summary).font(.headline).textSelection(.enabled)
            }

            Table(ordered, sortOrder: $sortOrder) {
                TableColumn("实际焦距", value: \.mm) { row in
                    HStack(spacing: 8) {
                        Button {
                            let start = ordered.prefix { $0.id != row.id }.reduce(0) { $0 + $1.paths.count }
                            let photos = ordered.flatMap { group in group.paths.map { FocalPhoto(path: $0, mm: group.mm) } }
                            if start < photos.count { openPhotos(photos, start) }
                        } label: {
                            FocalThumbnail(path: row.paths.first ?? row.sample_path, cache: thumbnails)
                        }
                        .buttonStyle(.plain).disabled(row.paths.isEmpty)
                        .help("查看照片，使用左右方向键翻页")
                        Text(row.mm.formatted(.number.grouping(.never).precision(.significantDigits(1...15))) + " mm")
                    }
                }
                .width(min: 145, ideal: 230)
                TableColumn("张数", value: \.count) { row in
                    Text(String(row.count))
                }
                TableColumn("占比", value: \.shareOrder) { row in
                    Text((Double(row.count) / Double(max(total, 1))).formatted(.percent.precision(.fractionLength(1))))
                }
            }
            .monospacedDigit()
            .frame(minHeight: 70, maxHeight: .infinity)
            .accessibilityLabel("各焦距照片统计")

            if estimate != nil || !details.isEmpty {
                ScrollView {
                    VStack(alignment: .leading, spacing: 8) {
                        if let estimate {
                            Text("推荐定焦").font(.headline)
                            Text(estimate).monospacedDigit().accessibilityIdentifier("primeEstimate")
                        }
                        if !details.isEmpty { Text(details).font(.callout).foregroundStyle(.secondary) }
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .textSelection(.enabled)
                }
                .frame(height: estimate == nil ? 62 : 122)
            }

            HStack {
                Spacer()
                Button("完成", action: close).keyboardShortcut(.defaultAction)
            }
        }
        .padding(20)
    }
}

final class FocalStatsWindow: NSWindow {
    private var onClose: (() -> Void)?

    static func show(rows: [FocalLengthRow], summary: String, details: String, estimate: String?,
                     onClose: @escaping () -> Void) -> FocalStatsWindow {
        let screen = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        let visible = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 640, height: 550)
        let width = min(640, visible.width)
        let height = min(550, visible.height)
        let frame = NSRect(x: visible.midX - width / 2, y: visible.midY - height / 2,
                           width: width, height: height)
        let window = FocalStatsWindow(contentRect: .zero, styleMask: [.titled, .closable, .resizable],
                                      backing: .buffered, defer: false)
        window.title = "焦距统计"
        window.isReleasedWhenClosed = false
        let view = FocalStatsView(rows: rows, total: rows.reduce(0) { $0 + $1.count },
                                  summary: summary, details: details, estimate: estimate,
                                  close: { [weak window] in window?.performClose(nil) },
                                  openPhotos: { [weak window] photos, start in window?.showPhotos(photos, start: start) })
        let hosting = NSHostingView(rootView: view)
        // The window owns its frame. A long Table must scroll instead of sizing the window to its rows.
        hosting.sizingOptions = []
        window.contentView = hosting
        let available = window.contentRect(forFrameRect: frame)
        window.contentMinSize = NSSize(width: min(440, available.width), height: min(370, available.height))
        window.setFrame(frame, display: false)
        window.onClose = onClose
        NSApp.activate(ignoringOtherApps: true)
        window.makeKeyAndOrderFront(nil)
        return window
    }

    override func close() {
        let completion = onClose
        onClose = nil
        for child in childWindows ?? [] {
            removeChildWindow(child)
            child.close()
        }
        super.close()
        completion?()
    }

    override func cancelOperation(_ sender: Any?) { performClose(sender) }

    private func showPhotos(_ photos: [FocalPhoto], start: Int) {
        for child in childWindows ?? [] { child.close() }
        let visible = screen?.visibleFrame ?? frame
        let width = min(960, visible.width), height = min(700, visible.height)
        let frame = NSRect(x: visible.midX - width / 2, y: visible.midY - height / 2, width: width, height: height)
        let window = FocalPhotoWindow(contentRect: .zero, styleMask: [.titled, .closable, .resizable],
                                      backing: .buffered, defer: false)
        window.title = "照片浏览"
        window.isReleasedWhenClosed = false
        let maxPixels = min(4096, Int(ceil(max(visible.width, visible.height) * backingScaleFactor)))
        let hosting = NSHostingView(rootView: FocalPhotoView(photos: photos, maxPixels: maxPixels, index: start))
        hosting.sizingOptions = []
        window.contentView = hosting
        let available = window.contentRect(forFrameRect: frame)
        window.contentMinSize = NSSize(width: min(360, available.width), height: min(240, available.height))
        window.setFrame(frame, display: false)
        addChildWindow(window, ordered: .above)
        window.makeKeyAndOrderFront(nil)
    }
}
