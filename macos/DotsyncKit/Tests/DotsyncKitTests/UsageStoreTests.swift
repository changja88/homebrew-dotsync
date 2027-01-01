import Foundation
import Testing
@testable import DotsyncKit

/// Every test's folder lives under this one, which goes away when the test
/// process exits. Swift Testing has no per-test teardown for free functions.
private let temporaryRoot: URL = {
    let root = FileManager.default.temporaryDirectory.appendingPathComponent("dotsynckit-\(UUID().uuidString)")
    atexit_b { try? FileManager.default.removeItem(at: root) }
    return root
}()

func temporaryDirectory() throws -> URL {
    let url = temporaryRoot.appendingPathComponent(UUID().uuidString)
    try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

@Test func storeSavesAndLoads() throws {
    let store = UsageStore(directory: try temporaryDirectory().appendingPathComponent("nested"))
    var file = UsageFile.empty
    file.active = "a"
    try store.save(file)
    #expect(store.load() == file)
    #expect(store.fileURL.lastPathComponent == "usage.json")
}

@Test func storeLoadsNothingBeforeTheFirstSave() throws {
    #expect(UsageStore(directory: try temporaryDirectory()).load() == nil)
}

@Test func storeKeepsTheChosenSort() throws {
    let store = UsageStore(directory: try temporaryDirectory().appendingPathComponent("nested"))
    #expect(store.loadSort() == .mostLeft)
    for sort in UsageSort.allCases {
        try store.save(sort)
        #expect(store.loadSort() == sort)
    }
    try Data("\"byName\"".utf8).write(to: store.sortURL)
    #expect(store.loadSort() == .mostLeft)
}

@Test func storeIgnoresAnUnreadableFile() throws {
    let store = UsageStore(directory: try temporaryDirectory())
    try Data("{\"version\": 1, \"accou".utf8).write(to: store.fileURL)
    #expect(store.load() == nil)
}

@Test func appLinksRoundTrip() {
    for link in [AppLink.open(), .open(.claude), .open(.codex), .use("changja00"), .relogin("a.b-c_d"),
                 .use("work", .codex), .relogin("work", .codex)] {
        #expect(AppLink(url: link.url) == link)
    }
    #expect(AppLink.use("bob").url.absoluteString == "dotsync://use?name=bob")
    #expect(AppLink(url: URL(string: "dotsync://use?name=bob&tool=x")!) == .use("bob", .claude))
}

@Test func appLinksRejectOtherURLs() {
    #expect(AppLink(url: URL(string: "https://example.com/use?name=bob")!) == nil)
    #expect(AppLink(url: URL(string: "dotsync://use")!) == nil)
    #expect(AppLink(url: URL(string: "dotsync://nope")!) == nil)
}

@Test func theAutoSwitchLinkRoundTrips() {
    #expect(AppLink.autoSwitch(.switchNow).url.absoluteString == "dotsync://auto-switch?why=switch")
    #expect(AppLink.autoSwitch(.refetch).url.absoluteString == "dotsync://auto-switch?why=refetch")
    for link in [AppLink.autoSwitch(.switchNow), .autoSwitch(.refetch), .autoSwitch(.switchNow, .codex)] {
        #expect(AppLink(url: link.url) == link)
    }
    #expect(AppLink(url: URL(string: "dotsync://auto-switch?why=x")!) == nil)
    #expect(AppLink(url: URL(string: "dotsync://auto-switch")!) == nil)
}
