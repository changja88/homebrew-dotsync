import DotsyncKit
import Foundation
import Observation
import UserNotifications
import WidgetKit

/// One tool's side of the 자동 교체 menu, and the run the checker wakes the app
/// for. A run of Claude's takes the 사용량 queue, so it never overlaps a
/// command the window started. Codex's may wait long for an answer to end, so
/// it holds no queue: the CLI's lock takes turns, command by command, as it
/// does with commands from elsewhere.
@MainActor
@Observable
final class AutoSwitchModel {
    let tool: AccountTool
    private(set) var settings: AutoSwitchSettings
    private(set) var log: [AutoSwitchLogEntry]
    private(set) var agent: AgentState
    private(set) var isRunning = false
    /// What the switch is turning to, while that takes (the notification
    /// prompt, launchctl): the switch shows it and can't be pressed again.
    private(set) var turning: Bool?
    /// Why turning auto switch on failed.
    var message: String?
    private let queue: CommandQueue?
    private let store: AutoSwitchStore?
    /// What the menu shows follows the files, whoever changed them: a list
    /// left stale there turns a click into the wrong account's flip.
    @ObservationIgnored private var watch: FolderWatch?

    init(tool: AccountTool, queue: CommandQueue?) {
        self.tool = tool
        self.queue = queue
        let store = AutoSwitchStore.shared(tool)
        self.store = store
        let settings = store?.loadSettings() ?? .off
        self.settings = settings
        log = store?.loadLog() ?? []
        agent = AgentRegistration.state(enabled: settings.enabled)
        watch = store?.watch { [weak self] in
            MainActor.assumeIsolated { self?.reload() }
        }
    }

    func reload() {
        settings = store?.loadSettings() ?? .off
        log = store?.loadLog() ?? []
        agent = AgentRegistration.state(enabled: settings.enabled)
    }

    /// Turning it on asks for notifications the first time (refused, auto
    /// switch still works) and puts the agent into launchd.
    func setEnabled(_ on: Bool) async {
        guard let store, turning == nil else { return }
        turning = on
        defer { turning = nil }
        message = nil
        if on {
            guard let wanted = AgentRegistration.wanted(),
                  AutoSwitchAgent.action(enabled: true, installed: nil, wanted: wanted) == .install else {
                message = "dotsync를 응용 프로그램 폴더에서 연 뒤 켜 주세요"
                return
            }
            if !settings.enabled {
                _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])
            }
            try? store.updateSettings { $0.enabled = true }
            do {
                try await Task.detached { try AgentRegistration.reconcile() }.value
            } catch {
                try? store.updateSettings { $0.enabled = false }
                let reason = (error as? AutoSwitchAgent.InstallFailure)?.message ?? error.localizedDescription
                message = "자동 교체를 켜지 못했어요 — \(reason)"
            }
        } else {
            try? store.updateSettings { $0.enabled = false }
            await Task.detached { try? AgentRegistration.reconcile() }.value
        }
        reload()
        // The widget's 사용 buttons come and go with it.
        WidgetCenter.shared.reloadAllTimelines()
    }

    func setRule(_ rule: AutoSwitchRule) {
        try? store?.updateSettings { $0.rule = rule }
        reload()
    }

    func setExcluded(_ name: String, _ excluded: Bool) {
        try? store?.updateSettings { settings in
            settings.excluded.removeAll { $0 == name }
            if excluded { settings.excluded.append(name) }
        }
        reload()
    }

    /// The checker's wake-up. Another arriving while one runs is dropped:
    /// the run reads the newest numbers anyway.
    func handle(_ request: AutoSwitchRequest) async {
        guard !isRunning, let store else { return }
        isRunning = true
        let previous = store.loadLog().first
        var entry: AutoSwitchLogEntry?
        if let accounts = AccountService.standard(tool, didSave: { WidgetCenter.shared.reloadAllTimelines() }) {
            let service = AutoSwitchService(accounts: accounts, store: store, gate: .of(tool))
            if let queue {
                await queue.run("자동 교체 중") { entry = await service.run(request) }
            } else {
                entry = await service.run(request)
            }
        } else if store.loadSettings().enabled {
            // Resting keeps every new live number from waking the app again.
            entry = AutoSwitchService.recordUnavailable(store, message: "dotsync를 찾을 수 없어요")
        }
        if let entry, let notice = AutoSwitchText.notification(for: entry, previous: previous, labels: labels(), tool: tool) {
            await AutoSwitchNotices.post(notice)
        }
        reload()
        NotificationCenter.default.post(name: .usageFileChanged, object: nil)
        WidgetCenter.shared.reloadAllTimelines()
        isRunning = false
        AppHooks.afterIntent?()
    }

    /// At launch: the agent follows the tools' settings and this copy of the app.
    static func reconcileAgent(_ models: [AutoSwitchModel]) {
        Task {
            await Task.detached { try? AgentRegistration.reconcile() }.value
            for model in models { model.reload() }
        }
    }

    private func labels() -> [String: String] {
        Dictionary((UsageStore.shared(tool)?.load()?.accounts ?? []).map { ($0.name, $0.label) },
                   uniquingKeysWith: { first, _ in first })
    }
}
