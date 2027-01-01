import Foundation
import Testing
@testable import DotsyncKit

private func codexService(use: String) throws -> (AccountService, FakeDotsync) {
    let paths = try FakeDotsync(script: "")
    let usagePath = try paths.file("usage.json", sampleReport)
    let usePath = try paths.file("use.json", use)
    let fake = try FakeDotsync(script: """
    case "$2" in
      usage) cat '\(usagePath)' ;;
      *) cat '\(usePath)' ;;
    esac
    """)
    let cli = DotsyncCLI(executable: fake.executable, environment: ["PATH": "/usr/bin:/bin"], accountTool: .codex)
    return (AccountService(cli: cli, store: UsageStore(directory: try temporaryDirectory(), tool: .codex)), fake)
}

@Test func codexAccountsUseTheirOwnCommandAndFiles() async throws {
    let (service, fake) = try codexService(
        use: #"{"name": "onelife", "label": "o", "email": "o@x", "logged_in": true, "still_on_old": ["chatgpt"]}"#)
    let claude = UsageStore(directory: service.store.fileURL.deletingLastPathComponent())

    guard case .switched(let file, let stillOnOld) = await service.use("onelife") else {
        Issue.record("expected a switch"); return
    }

    #expect(stillOnOld == ["chatgpt"])
    #expect(fake.calls().map { Array($0.prefix(2)) } == [["codex-account", "use"], ["codex-account", "usage"]])
    #expect(service.store.load() == file)
    // The widgets and the auto-switch checker read Claude's file only.
    #expect(claude.load() == nil)
}

@Test func codexAndClaudeKeepTheirOwnSort() throws {
    let directory = try temporaryDirectory()
    try UsageStore(directory: directory, tool: .codex).save(.resetSoonest)
    #expect(UsageStore(directory: directory).loadSort() == .mostLeft)
    #expect(UsageStore(directory: directory, tool: .codex).loadSort() == .resetSoonest)
}

@Test func claudesFilesKeepTheirNames() throws {
    let store = UsageStore(directory: URL(fileURLWithPath: "/g"))
    #expect([store.fileURL, store.liveURL, store.sortURL].map(\.lastPathComponent)
        == ["usage.json", "live-usage.json", "account-sort.json"])
}

@Test func saveKeepsTheLoginInUseWithoutABrowser() async throws {
    let (service, fake) = try codexService(use: #"{"name": "work", "label": "work", "email": "w@x", "logged_in": true}"#)
    #expect(try await service.save("work").get().email == "w@x")
    #expect(fake.calls() == [["codex-account", "save", "--json", "--", "work"]])
}

@Test func aSwitchEverythingFollowedSaysNothing() {
    #expect(AccountText.stillOnOld([]) == nil)
}

@Test func whatDidNotFollowASwitchIsSaid() throws {
    #expect(try #require(AccountText.stillOnOld(["chatgpt"])).contains("ChatGPT 앱"))
    let both = try #require(AccountText.stillOnOld(["daemon", "chatgpt"]))
    #expect(both.contains("daemon restart") && both.contains("ChatGPT 앱"))
}

@Test func codexErrorsReadInKorean() {
    for code in ["codex_missing", "codex_busy", "codex_unreachable", "unsupported_store", "already_saved", "name_taken"] {
        let text = AccountText.failure(CLIError(code: code, message: "raw"), tool: .codex)
        #expect(text != "raw", "\(code)")
    }
    #expect(AccountText.failure(CLIError(code: "failed", message: "raw"), tool: .codex) == "raw")
}
