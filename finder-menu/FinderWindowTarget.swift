import AppKit
import CoreGraphics

/// A Finder toolbar click can arrive without a URL in a File Provider directory.
struct FinderWindowTarget: Equatable {
    enum Resolution {
        case paths([URL])
        case needsAnotherClick
        case unavailable
    }

    let processID: pid_t
    let windowID: CGWindowID

    static func capture() -> Self? {
        guard let finder = NSWorkspace.shared.frontmostApplication, finder.bundleIdentifier == "com.apple.finder",
              let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                       kCGNullWindowID) as? [[String: Any]],
              let window = windows.first(where: {
                  ($0[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == finder.processIdentifier
                      && ($0[kCGWindowLayer as String] as? Int) == 0
              }), let id = window[kCGWindowNumber as String] as? CGWindowID else { return nil }
        return Self(processID: finder.processIdentifier, windowID: id)
    }

    /// Call after the menu action, off the main thread. Finder may be waiting for menu(for:) to return.
    func resolve(selectedPhotos: Bool) -> Resolution {
        guard Self.capture() == self else { return .unavailable }
        let finder = NSAppleEventDescriptor(processIdentifier: processID)
        let access = AEDeterminePermissionToAutomateTarget(finder.aeDesc, AEEventClass(kAECoreSuite),
                                                            AEEventID(kAEGetData), false)
        if access == errAEEventWouldRequireUserConsent {
            let decision = AEDeterminePermissionToAutomateTarget(finder.aeDesc, AEEventClass(kAECoreSuite),
                                                                 AEEventID(kAEGetData), true)
            // The user could have changed tabs while the system was requesting permission.
            return decision == noErr ? .needsAnotherClick : .unavailable
        }
        guard access == noErr, let urls = readURLs(from: finder, selectedPhotos: selectedPhotos),
              !urls.isEmpty, Self.capture() == self else {
            return .unavailable
        }
        return .paths(urls)
    }

    func readURLs(from finder: NSAppleEventDescriptor, selectedPhotos: Bool) -> [URL]? {
        typealias Descriptor = NSAppleEventDescriptor
        func object(_ type: OSType, form: Int, key: Descriptor, in container: Descriptor) -> Descriptor? {
            let record = Descriptor.record()
            record.setDescriptor(Descriptor(typeCode: type), forKeyword: AEKeyword(keyAEDesiredClass))
            record.setDescriptor(Descriptor(enumCode: OSType(form)), forKeyword: AEKeyword(keyAEKeyForm))
            record.setDescriptor(key, forKeyword: AEKeyword(keyAEKeyData))
            record.setDescriptor(container, forKeyword: AEKeyword(keyAEContainer))
            return record.coerce(toDescriptorType: DescType(typeObjectSpecifier))
        }
        func getProperty(_ key: OSType, of container: Descriptor) -> Descriptor? {
            guard let property = object(typeProperty, form: formPropertyID, key: Descriptor(typeCode: key),
                                        in: container) else { return nil }
            let event = Descriptor(eventClass: AEEventClass(kAECoreSuite), eventID: AEEventID(kAEGetData),
                                   targetDescriptor: finder, returnID: AEReturnID(kAutoGenerateReturnID),
                                   transactionID: AETransactionID(kAnyTransactionID))
            event.setParam(property, forKeyword: AEKeyword(keyDirectObject))
            guard let reply = try? event.sendEvent(options: [.waitForReply, .neverInteract], timeout: 1),
                  (reply.paramDescriptor(forKeyword: AEKeyword(keyErrorNumber))?.int32Value ?? 0) == 0 else { return nil }
            return reply.paramDescriptor(forKeyword: AEKeyword(keyDirectObject))
        }
        func fileURL(of item: Descriptor) -> URL? {
            guard let text = getProperty(OSType(pURL), of: item)?.stringValue,
                  let url = URL(string: text), url.isFileURL, url.host == nil || url.host == "" || url.host == "localhost",
                  url.path.hasPrefix("/"), !url.path.contains("\0") else { return nil }
            return url
        }
        if selectedPhotos {
            // Finder's selection is the selection in its front window. resolve() verifies
            // the same window before and after requesting it.
            guard let selection = getProperty(NSHFSTypeCodeFromFileType("'sele'"), of: .null()) else { return nil }
            let items: [Descriptor]
            if selection.descriptorType == typeAEList {
                guard selection.numberOfItems > 0 else { return [] }
                items = (1...selection.numberOfItems).compactMap { selection.atIndex($0) }
            } else {
                items = [selection]
            }
            var photos: [URL] = []
            for item in items {
                guard let url = fileURL(of: item) else { return nil }
                if !url.hasDirectoryPath && ["jpg", "jpeg"].contains(url.pathExtension.lowercased()) {
                    photos.append(url)
                }
            }
            return photos
        }
        // Finder.sdef: fvtg = window target; cfol and cdis = concrete folders and disks.
        guard let window = object(cWindow, form: formUniqueID, key: Descriptor(int32: Int32(bitPattern: windowID)),
                                  in: Descriptor.null()),
              let target = getProperty(NSHFSTypeCodeFromFileType("'fvtg'"), of: window),
              let kind = target.forKeyword(AEKeyword(keyAEDesiredClass))?.typeCodeValue,
              [NSHFSTypeCodeFromFileType("'cfol'"), NSHFSTypeCodeFromFileType("'cdis'")].contains(kind),
              let url = fileURL(of: target),
              !["savedsearch", "cannedsearch"].contains(url.pathExtension.lowercased()) else { return nil }
        return [url]
    }
}
