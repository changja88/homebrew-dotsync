import AppIntents
import DotsyncKit
import Foundation
import UserNotifications
import WidgetKit

// AudioPlaybackIntent makes the system run these in the app process,
// launching it without a window if needed (spike Q1, 2026-10-04). The widget
// extension is sandboxed and could not run dotsync itself.

/// ↻ on the widget: reads the accounts of the tools it shows.
struct RefreshIntent: AudioPlaybackIntent {
    static let title: LocalizedStringResource = "사용량 새로고침"

    /// `AccountTool` raw values.
    @Parameter(title: "도구")
    var tools: [String]

    init() {
        tools = [AccountTool.claude.rawValue]
    }

    init(_ tools: [AccountTool]) {
        self.tools = tools.map(\.rawValue)
    }

    // macOS redraws the widget only once perform() returns, so it marks the
    // file and returns; the app finishes the refresh while the widget shows
    // 조회 중….
    func perform() async throws -> some IntentResult {
        await IntentWork.startRefresh(tools.compactMap(AccountTool.init(rawValue:)))
        return .result()
    }
}

/// "사용" on the widget.
struct UseAccountIntent: AudioPlaybackIntent {
    static let title: LocalizedStringResource = "계정 사용"

    @Parameter(title: "계정")
    var name: String

    /// An `AccountTool` raw value.
    @Parameter(title: "도구")
    var tool: String

    init() {
        tool = AccountTool.claude.rawValue
    }

    init(name: String, tool: AccountTool) {
        self.name = name
        self.tool = tool.rawValue
    }

    func perform() async throws -> some IntentResult {
        await IntentWork.begin()
        let tool = AccountTool(rawValue: tool) ?? .claude
        if let block = AutoSwitchStore.shared(tool)?.manualSwitchBlock() {
            // A widget drawn before auto switch was turned on still has the
            // button: nothing switches, `finish` redraws the widget without
            // it, and a notification says why.
            await AutoSwitchNotices.post(AutoSwitchNotice(title: "자동 교체", body: block))
        } else if let service = await IntentWork.service(tool) {
            switch await service.use(name) {
            case .switched(_, let stillOnOld):
                if let note = AccountText.stillOnOld(stillOnOld) { await IntentWork.tell(note, about: tool) }
            case .needsConfirmation:
                // The login in use changed since the last refresh; ask in the window.
                await IntentWork.open(AppLink.use(name, tool).url)
            case .failed(let error) where tool == .codex:
                // Usually an answer under way, which is no failed refresh.
                await IntentWork.tell(AccountText.failure(error, tool: tool), about: tool)
            case .failed(let error):
                service.report(failure: error.message)
            }
        }
        await IntentWork.finish()
        return .result()
    }
}

/// ↻ on "지금 사용 중" while it shows Claude's own numbers for the account in
/// use: they are in live-usage.json already, so it only returns. A plain
/// AppIntent runs in the widget extension, and the system reloads the
/// widget's timeline once perform() returns, outside its daily budget
/// (WidgetKit, "Adding interactivity to widgets and Live Activities").
struct ShowLiveIntent: AppIntent {
    static let title: LocalizedStringResource = "실시간 사용량 보기"

    func perform() async throws -> some IntentResult {
        // The card shows as loading until the widget is drawn again, which
        // takes a blink: held for a moment so a press shows even when the
        // numbers have not moved.
        try await Task.sleep(for: .milliseconds(600))
        return .result()
    }
}

/// ↻ on "맥 상태": the widget reads the machine itself when its timeline is
/// reloaded, which the system does once perform() returns. Like ShowLiveIntent
/// it runs in the widget extension and wakes nothing else.
struct ReadSystemStatsIntent: AppIntent {
    static let title: LocalizedStringResource = "맥 상태 다시 읽기"

    func perform() async throws -> some IntentResult {
        .result()
    }
}

@MainActor
enum IntentWork {
    /// Intents still at work; the app keeps running until this is 0.
    private(set) static var running = 0

    static func begin() {
        running += 1
    }

    /// Marks the tools' usage files before returning, then refreshes in the
    /// background, the tools at the same time.
    static func startRefresh(_ tools: [AccountTool]) {
        for tool in tools {
            begin()
            guard let service = service(tool) else {
                finish()
                continue
            }
            service.markRefreshing()
            Task {
                _ = await RefreshGate.of(tool).refresh(service)
                finish()
            }
        }
    }

    /// The service, or nil after noting in the tool's usage file why there is none.
    static func service(_ tool: AccountTool) -> AccountService? {
        if let service = AccountService.standard(tool, didSave: { WidgetCenter.shared.reloadAllTimelines() }) {
            return service
        }
        if let store = UsageStore.shared(tool) {
            try? store.save(UsageMerge.failed(previous: store.load(), message: "dotsync를 찾을 수 없어요"))
        }
        return nil
    }

    /// A notification: the widget has no room for a sentence. macOS asks the
    /// person once whether dotsync may send any.
    static func tell(_ text: String, about tool: AccountTool) async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
        await AutoSwitchNotices.post(AutoSwitchNotice(title: "\(AccountText.accountsName(tool)) 계정", body: text))
    }

    static func open(_ url: URL) {
        AppHooks.open?(url)
    }

    static func finish() {
        running -= 1
        NotificationCenter.default.post(name: .usageFileChanged, object: nil)
        WidgetCenter.shared.reloadAllTimelines()
        AppHooks.afterIntent?()
    }
}
