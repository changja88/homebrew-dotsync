import AppIntents
import DotsyncKit
import SwiftUI
import WidgetKit

/// The widget (approved mockup "위젯 A") in two sizes. Content margins are
/// off and the 14 pt padding is ours, so the widths below add up and no
/// reset time gets cut. Large is a 344 pt square here; extra large is as tall
/// and about twice as wide, so it puts the list beside the in-use card.
struct AccountsWidgetView: View {
    let entry: UsageEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        AccountsWidgetContent(entry: entry, wide: family == .systemExtraLarge)
            .modifier(WidgetChrome(tool: .claude))
    }
}

struct InUseWidgetView: View {
    let entry: UsageEntry

    var body: some View {
        InUseWidgetContent(entry: entry).modifier(WidgetChrome())
    }
}

struct AccountListWidgetView: View {
    let entry: UsageEntry
    @Environment(\.widgetFamily) private var family

    var body: some View {
        AccountListWidgetContent(entry: entry, medium: family == .systemMedium)
            .modifier(WidgetChrome(tool: entry.tool))
    }
}

/// What every dotsync widget wears: Korean, the pastel ground, a tap opens
/// the app, at `tool`'s accounts.
struct WidgetChrome: ViewModifier {
    var tool: AccountTool? = nil

    func body(content: Content) -> some View {
        content
            // Live times are formatted in the environment's language, which is
            // English in the widget whatever the bundle declares; a style's
            // own locale is overridden by it.
            .environment(\.locale, Locale(identifier: "ko_KR"))
            .containerBackground(for: .widget) { WidgetBackdrop() }
            .widgetURL(AppLink.open(tool).url)
    }
}

/// "지금 사용 중" (medium): the header over the two tools' accounts in use, side
/// by side (approved mockup "A안"). Without any GPT account, Claude's card
/// alone, in the whole width.
struct InUseWidgetContent: View {
    let entry: UsageEntry

    var body: some View {
        let showsCodex = !entry.codex.isEmpty
        let claude = UsageText.updateStatus(entry.file, live: entry.live, now: entry.date)
        let codex = UsageText.updateStatus(entry.codex, now: entry.date)
        VStack(alignment: .leading, spacing: 7) {
            WidgetHeader(title: showsCodex ? "지금 사용 중" : "Claude 사용량",
                         status: showsCodex ? UsageText.updateStatus(over: [claude, codex]) : claude,
                         // Claude's numbers may be on disk already: drawn
                         // again, without waking the app to read every
                         // account. When they fell well below the probe, only
                         // a probe can say which is true.
                         refreshes: (UsageMerge.liveIsCurrent(entry.file, entry.live) ? [] : [.claude])
                             + (showsCodex ? [.codex] : []))
            // From a press of ↻ until the widget is drawn again, the system
            // shows the numbers as loading.
            Group {
                if showsCodex {
                    HStack(spacing: 8) {
                        InUseHalf(tool: .claude, file: entry.file, now: entry.date)
                        InUseHalf(tool: .codex, file: entry.codex, now: entry.date)
                    }
                } else {
                    InUseCard(layout: WidgetLayout(file: entry.file, now: entry.date, sort: entry.sort), now: entry.date,
                              loading: entry.file.isRefreshing(at: entry.date), stacked: false, fills: true)
                }
            }
            .invalidatableContent()
        }
        .padding(14)
    }
}

/// One tool's account in use, half the medium widget wide (154 pt): the tool
/// and the account, the week's ring, and when the week resets.
struct InUseHalf: View {
    let tool: AccountTool
    let file: UsageFile
    let now: Date

    var body: some View {
        Link(destination: destination) {
            VStack(alignment: .leading, spacing: 0) {
                HStack(spacing: 5) {
                    Circle().fill(tool.tint).frame(width: 7, height: 7)
                    Text(AccountText.accountsName(tool)).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize()
                    Spacer(minLength: 4)
                    Text(title).font(.system(size: 13, weight: .bold))
                        .lineLimit(1).minimumScaleFactor(0.75).truncationMode(.middle)
                }
                Spacer(minLength: 0)
                if isLoginLost {
                    Label("로그인이 풀렸어요", systemImage: "exclamationmark.triangle")
                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(.orange)
                    Spacer(minLength: 0)
                } else {
                    numbers.redacted(reason: file.isRefreshing(at: now) ? .placeholder : [])
                }
            }
            // Not a link's blue.
            .foregroundStyle(Color.primary)
            .padding(.horizontal, 11).padding(.vertical, 9)
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
            .background(GlassPanel(cornerRadius: 16, tint: tool.tint, tintStrength: 0.14, shadowRadius: 2))
        }
    }

    @ViewBuilder private var numbers: some View {
        HStack(spacing: 9) {
            UsageRing(percent: week?.percent ?? 0).frame(width: 42, height: 42)
            VStack(alignment: .leading, spacing: 0) {
                Text(week.map { "\($0.percent)%" } ?? "—")
                    .font(.system(size: 21, weight: .bold, design: .rounded)).monospacedDigit()
                    .opacity(UsageText.isReset(week, now: now) ? 0.4 : 1)
                CountdownText(reset: week?.resetsAt, now: now, after: true)
                    .font(.system(size: 10.5)).foregroundStyle(.secondary)
                    .lineLimit(1).minimumScaleFactor(0.85)
            }
        }
        Spacer(minLength: 0)
        if let expiry, UsageText.loginExpiresSoon(expiry, now: now) {
            LoginExpiryLabel(date: expiry, now: now, size: 10.5)
        } else if current == nil, file.unsavedSeat != nil {
            Text("저장 안 된 로그인").font(.system(size: 10.5, weight: .semibold)).foregroundStyle(.orange)
        } else if week?.resetsAt != nil {
            WeekResetLine(window: week, size: 10.5)
        }
    }

    private var current: AccountUsage? { file.activeAccount }
    private var week: UsageWindow? { current?.sevenDay ?? file.unsavedSeat?.sevenDay }
    private var expiry: Date? { current?.loginExpiresAt }
    private var isLoginLost: Bool { (current?.status ?? file.unsavedSeat?.status) == .loginRequired }

    private var title: String {
        current?.label ?? file.unsavedSeat.map { $0.email ?? "알 수 없는 계정" } ?? "로그인 안 됨"
    }

    /// The account's 다시 로그인 when that is what it needs.
    private var destination: URL {
        if let current, isLoginLost || UsageText.loginExpiresSoon(expiry, now: now) {
            return AppLink.relogin(current.name, tool).url
        }
        return AppLink.open(tool).url
    }
}

/// "Claude 계정", "GPT 계정": one tool's other accounts. Large holds seven:
/// seven rows 5 pt apart are about 36.7 pt each in the 287 pt under the
/// header; "외 n개" would not fit under them, so it takes the seventh's place.
/// Medium holds two, with room for "외 n개" under them.
struct AccountListWidgetContent: View {
    let entry: UsageEntry
    var medium = false

    var body: some View {
        let layout = WidgetLayout(file: entry.file, now: entry.date, sort: entry.sort,
                                  maxRows: medium ? WidgetLayout.mediumRows : WidgetLayout.extraLargeRows,
                                  moreTakesARow: !medium, autoSwitchOn: entry.autoSwitchOn)
        let loading = entry.file.isRefreshing(at: entry.date)
        VStack(alignment: .leading, spacing: 7) {
            WidgetHeader(title: "\(AccountText.accountsName(entry.tool)) 계정",
                         status: UsageText.updateStatus(entry.file, now: entry.date), refreshes: [entry.tool])
            if layout.rows.isEmpty {
                Text("다른 계정이 없어요 — 앱에서 추가해 주세요")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                AccountRows(tool: entry.tool, layout: layout, now: entry.date, loading: loading, nameWidth: 96, spacing: 5)
            }
            MoreLink(tool: entry.tool, hidden: layout.hidden)
        }
        .padding(14)
    }
}

struct AccountsWidgetContent: View {
    let entry: UsageEntry
    let wide: Bool

    private var header: some View {
        WidgetHeader(title: "Claude 사용량", status: UsageText.updateStatus(entry.file, now: entry.date),
                     refreshes: [.claude])
    }

    var body: some View {
        let layout = WidgetLayout(file: entry.file, now: entry.date, sort: entry.sort,
                                  maxRows: wide ? WidgetLayout.extraLargeRows : WidgetLayout.maxRows,
                                  autoSwitchOn: entry.autoSwitchOn)
        // While a refresh runs, the numbers show as skeleton blocks.
        let loading = entry.file.isRefreshing(at: entry.date)
        Group {
            if wide {
                HStack(alignment: .top, spacing: 14) {
                    VStack(alignment: .leading, spacing: 8) {
                        header
                        InUseCard(layout: layout, now: entry.date, loading: loading, stacked: true, fills: true)
                        MoreLink(tool: .claude, hidden: layout.hidden)
                    }
                    .frame(width: 236)
                    AccountRows(tool: .claude, layout: layout, now: entry.date, loading: loading, nameWidth: 120)
                }
            } else {
                VStack(alignment: .leading, spacing: 7) {
                    header
                    InUseCard(layout: layout, now: entry.date, loading: loading, stacked: false, fills: false)
                    AccountRows(tool: .claude, layout: layout, now: entry.date, loading: loading, nameWidth: 96)
                    MoreLink(tool: .claude, hidden: layout.hidden)
                }
            }
        }
        .padding(14)
    }
}

/// "Claude 사용량", when the values were read, ↻.
struct WidgetHeader: View {
    let title: String
    let status: UsageText.UpdateStatus
    /// The tools whose accounts ↻ reads; none: it only draws again what is
    /// on disk.
    let refreshes: [AccountTool]

    var body: some View {
        HStack(spacing: 8) {
            Text(title).font(.system(size: 13, weight: .bold))
            // A live time takes all the width it might need, so it is
            // right-aligned in it to sit next to ↻.
            UpdateStatusText(status: status)
                .font(.system(size: 11)).foregroundStyle(.secondary)
                .multilineTextAlignment(.trailing)
                .frame(maxWidth: .infinity, alignment: .trailing)
            if status == .refreshing {
                // 조회 중 already: another press would only wait on this one,
                // so there is nothing to press.
                RefreshIcon().opacity(0.4)
            } else if refreshes.isEmpty {
                Button(intent: ShowLiveIntent()) { RefreshIcon() }
                    .buttonStyle(.plain)
            } else {
                Button(intent: RefreshIntent(refreshes)) { RefreshIcon() }
                    .buttonStyle(.plain)
            }
        }
        .frame(height: 22)
    }
}

/// ↻ in a widget's header.
struct RefreshIcon: View {
    var body: some View {
        Image(systemName: "arrow.clockwise")
            .font(.system(size: 10, weight: .bold))
            .frame(width: 24, height: 24)
            .background(GlassPanel(cornerRadius: 12, milk: 0.7, shadowRadius: 0))
    }
}

/// The other accounts. Rows grow into the room left, up to 50 pt each.
struct AccountRows: View {
    let tool: AccountTool
    let layout: WidgetLayout
    let now: Date
    let loading: Bool
    let nameWidth: CGFloat
    var spacing: CGFloat = 6

    var body: some View {
        VStack(spacing: spacing) {
            ForEach(layout.rows) { account in
                AccountBox(tool: tool, account: account, now: now, confirmFirst: layout.switchNeedsConfirmation,
                           showsUse: layout.showsUseButtons, loading: loading, nameWidth: nameWidth)
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }
}

/// "외 n개 · 앱에서 보기" for the accounts that don't fit.
struct MoreLink: View {
    let tool: AccountTool
    let hidden: Int

    var body: some View {
        if hidden > 0 {
            Link(destination: AppLink.open(tool).url) {
                HStack(spacing: 3) {
                    Text("외 \(hidden)개 · 앱에서 보기")
                    Image(systemName: "chevron.right").font(.system(size: 7, weight: .bold))
                }
                .font(.system(size: 10.5)).foregroundStyle(.secondary)
                .padding(.leading, 4)
            }
        }
    }
}

/// "조회 중…", "갱신 실패", "갱신 전", or how long ago the values were read —
/// a live text that ages by itself between timeline entries.
struct UpdateStatusText: View {
    let status: UsageText.UpdateStatus

    var body: some View {
        switch status {
        case .refreshing: Text("조회 중…")
        case .failed: Text("갱신 실패")
        case .never: Text("갱신 전")
        case .fetched(let at): agoText(at)
        }
    }
}

/// "지금", "3분 전", "2시간 전", "어제" — counts up by itself. A `Text`, not a
/// view, so it can sit inside another text.
func agoText(_ date: Date) -> Text {
    Text(.currentDate, format: SystemFormatStyle.DateReference(
        to: date, allowedFields: [.day, .hour, .minute], maxFieldCount: 2, thresholdField: .day))
}

/// "3시간 44분", "6일 20시간" until a reset, counting down by itself;
/// "초기화됨" from the timeline entry at the reset on.
struct CountdownText: View {
    let reset: Date?
    let now: Date
    /// Adds " 후": "3시간 44분 후".
    var after = false

    var body: some View {
        switch UsageText.countdown(to: reset, now: now) {
        case .unknown: Text("—")
        case .passed: Text("초기화됨")
        case .until(let date):
            let left = Text(.currentDate, format: SystemFormatStyle.DateOffset(
                to: date, allowedFields: [.day, .hour, .minute], maxFieldCount: 2, sign: .never))
            if after { Text("\(left) 후") } else { left }
        }
    }
}

struct InUseCard: View {
    let layout: WidgetLayout
    let now: Date
    let loading: Bool
    /// Extra large: the ring over its reset date.
    let stacked: Bool
    /// The card takes the height left, its rings centered in it.
    let fills: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                if let account = layout.current, UsageText.loginExpiresSoon(account.loginExpiresAt, now: now) {
                    Link(destination: AppLink.relogin(account.name).url) {
                        LoginExpiryLabel(date: account.loginExpiresAt, now: now, size: 11)
                    }
                } else {
                    Text("지금 사용 중").font(.system(size: 11)).foregroundStyle(.secondary)
                }
                Spacer(minLength: 8)
                HStack(spacing: 5) {
                    if layout.current != nil || layout.unsavedSeat != nil {
                        Circle().fill(.blue).frame(width: 7, height: 7)
                    }
                    Text(title).font(.system(size: 13, weight: .bold))
                        .lineLimit(1).minimumScaleFactor(0.75).truncationMode(.middle)
                }
            }
            if layout.current?.status == .loginRequired {
                HStack {
                    Label("로그인이 풀렸어요", systemImage: "exclamationmark.triangle")
                        .font(.system(size: 11, weight: .semibold)).foregroundStyle(.orange)
                    Spacer()
                    if let name = layout.current?.name {
                        Link(destination: AppLink.relogin(name).url) { PillLabel(text: "앱 열기", prominent: false) }
                    }
                }
            } else if stacked {
                VStack(alignment: .leading, spacing: 22) {
                    RingMetric(title: "주간", window: week, now: now, ringSize: 72)
                    WeekResetLine(window: week)
                }
                .frame(maxHeight: fills ? .infinity : nil)
                .redacted(reason: loading ? .placeholder : [])
            } else {
                HStack(spacing: 12) {
                    RingMetric(title: "주간", window: week, now: now)
                    WeekResetDate(window: week)
                }
                .frame(maxHeight: fills ? .infinity : nil)
                .redacted(reason: loading ? .placeholder : [])
            }
        }
        .frame(maxHeight: fills ? .infinity : nil, alignment: .top)
        .padding(.horizontal, 12).padding(.vertical, 10)
        .background(GlassPanel(cornerRadius: 16, tint: .blue, tintStrength: 0.16, shadowRadius: 2))
    }

    private var title: String {
        if let current = layout.current { return current.label }
        if let seat = layout.unsavedSeat { return "\(seat.email ?? "알 수 없는 계정") · 저장 안 됨" }
        return "로그인 안 됨"
    }

    private var week: UsageWindow? { layout.current?.sevenDay ?? layout.unsavedSeat?.sevenDay }
}

/// "로그인 2일 남음": a widget says this only from three days before, in orange,
/// red once the date has passed. A press opens the account's 다시 로그인.
struct LoginExpiryLabel: View {
    let date: Date?
    let now: Date
    let size: CGFloat
    var icon = true

    var body: some View {
        HStack(spacing: 3) {
            if icon { Image(systemName: "exclamationmark.triangle.fill").font(.system(size: size - 1)) }
            Text("로그인 \(UsageText.loginLeft(date, now: now))")
                .font(.system(size: size, weight: .semibold)).lineLimit(1).minimumScaleFactor(0.8)
        }
        .foregroundStyle(UsageText.loginExpired(date, now: now) ? Color.red : Color.orange)
    }
}

/// "초기화" over the weekly reset's date, beside the in-use card's ring. Claude
/// dropped the five-hour limit for the $200 plan (2026-10-30), which left the
/// week alone in the card.
struct WeekResetDate: View {
    let window: UsageWindow?

    var body: some View {
        if window?.resetsAt != nil {
            VStack(alignment: .trailing, spacing: 1) {
                Text("초기화").font(.system(size: 10.5)).foregroundStyle(.secondary)
                Text(UsageText.resetDate(of: window)).font(.system(size: 13, weight: .semibold)).monospacedDigit()
            }
            .fixedSize()
        }
    }
}

/// "11/6(금) 21:44 초기화" under a ring: the extra large widget's, or half of
/// "지금 사용 중".
struct WeekResetLine: View {
    let window: UsageWindow?
    var size: CGFloat = 11

    var body: some View {
        if window?.resetsAt != nil {
            Text("\(Text(UsageText.resetDate(of: window)).bold()) 초기화")
                .font(.system(size: size)).foregroundStyle(.secondary)
        }
    }
}

/// The in-use card's metric: ring, then label, big percent and
/// "3시간 44분 후" stacked beside it. 88 pt of text room fits "6일 23시간 후".
struct RingMetric: View {
    let title: String
    let window: UsageWindow?
    let now: Date
    var ringSize: CGFloat = 44

    var body: some View {
        HStack(spacing: ringSize > 50 ? 12 : 8) {
            UsageRing(percent: window?.percent ?? 0, lineWidth: ringSize > 50 ? 8 : 5)
                .frame(width: ringSize, height: ringSize)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.system(size: 10.5)).foregroundStyle(.secondary)
                Text(window.map { "\($0.percent)%" } ?? "—")
                    .font(.system(size: ringSize > 50 ? 28 : 21, weight: .bold, design: .rounded)).monospacedDigit()
                    .opacity(UsageText.isReset(window, now: now) ? 0.4 : 1)
                CountdownText(reset: window?.resetsAt, now: now, after: true)
                    .font(.system(size: 10.5)).foregroundStyle(.secondary)
                    .lineLimit(1).minimumScaleFactor(0.85)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// One other account: a glass row, 36 to 50 pt — name, the week, "사용"
/// (none while auto switch is on).
struct AccountBox: View {
    let tool: AccountTool
    let account: AccountUsage
    let now: Date
    let confirmFirst: Bool
    var showsUse = true
    let loading: Bool
    let nameWidth: CGFloat

    var body: some View {
        HStack(spacing: 7) {
            VStack(alignment: .leading, spacing: 1) {
                Text(account.label).font(.system(size: 13, weight: .semibold))
                    .lineLimit(1).minimumScaleFactor(0.75)
                if UsageText.loginExpiresSoon(account.loginExpiresAt, now: now) {
                    Link(destination: AppLink.relogin(account.name, tool).url) {
                        LoginExpiryLabel(date: account.loginExpiresAt, now: now, size: 9, icon: false)
                    }
                }
                if account.status == .error, let at = account.fetchedAt {
                    Text("\(agoText(at)) 값").font(.system(size: 8.5)).foregroundStyle(.secondary)
                        .lineLimit(1).minimumScaleFactor(0.8)
                }
            }
            .frame(width: nameWidth, alignment: .leading)
            switch WidgetLayout.kind(of: account, now: now) {
            case .metrics:
                RowMetric(window: account.sevenDay, now: now)
                    .redacted(reason: loading ? .placeholder : [])
                if showsUse { useButton }
            case .fullWeek(let reset):
                Text("\(Text(UsageText.resetDate(reset)).bold()) 초기화")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
                    .lineLimit(1).minimumScaleFactor(0.8)
                    .redacted(reason: loading ? .placeholder : [])
                Spacer(minLength: 0)
            case .loginLost:
                Label("로그인이 풀렸어요", systemImage: "exclamationmark.triangle")
                    .font(.system(size: 11, weight: .semibold)).foregroundStyle(.orange)
                Spacer(minLength: 0)
                Link(destination: AppLink.relogin(account.name, tool).url) { PillLabel(text: "앱 열기", prominent: false) }
            }
        }
        .padding(.leading, 10).padding(.trailing, 8)
        .frame(minHeight: 36, maxHeight: 50)
        // A used-up week: the row is tinted red.
        .background(GlassPanel(cornerRadius: 12, tint: account.isWeekUsedUp(now: now) ? .red : nil, tintStrength: 0.1,
                               milk: 0.62, shadowRadius: 2))
    }

    @ViewBuilder private var useButton: some View {
        if confirmFirst {
            Link(destination: AppLink.use(account.name, tool).url) { PillLabel(text: "사용", prominent: true) }
        } else {
            Button(intent: UseAccountIntent(name: account.name, tool: tool)) { PillLabel(text: "사용", prominent: true) }
                .buttonStyle(.plain)
        }
    }
}

/// A row's metric: bar over the time left, and the percent beside both,
/// centered on them.
struct RowMetric: View {
    let window: UsageWindow?
    let now: Date

    var body: some View {
        HStack(alignment: .center, spacing: 6) {
            VStack(alignment: .leading, spacing: 8) {
                UsageBar(percent: window?.percent ?? 0, height: 6)
                CountdownText(reset: window?.resetsAt, now: now)
                    .font(.system(size: 10)).foregroundStyle(.secondary)
                    .lineLimit(1).minimumScaleFactor(0.8)
            }
            Text(window.map { "\($0.percent)%" } ?? "—")
                .font(.system(size: 14, weight: (window?.percent ?? 0) >= 85 ? .heavy : .bold, design: .rounded))
                .monospacedDigit().fixedSize()
                .opacity(UsageText.isReset(window, now: now) ? 0.4 : 1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// "사용" and "앱 열기". Clear, tinted and the dimmed desktop draw everything
/// in one color, so the blue fill turns into a plain one there — white text
/// on white would vanish.
struct PillLabel: View {
    let text: String
    let prominent: Bool
    @Environment(\.widgetRenderingMode) private var renderingMode

    var body: some View {
        let blue = prominent && renderingMode == .fullColor
        Text(text).font(.system(size: 11, weight: .semibold))
            .foregroundStyle(blue ? AnyShapeStyle(.white) : AnyShapeStyle(.primary))
            .padding(.horizontal, 8).frame(height: 24)
            .background {
                if blue {
                    BlueFill()
                } else {
                    GlassPanel(cornerRadius: 11, milk: 0.7, shadowRadius: 0)
                }
            }
            .fixedSize()
    }
}

/// The mockup's pastel light on a pale ground, so the glass cards have
/// something to sit on. The dimmed desktop replaces it with the system's own.
struct WidgetBackdrop: View {
    @Environment(\.colorScheme) private var colorScheme

    var body: some View {
        ZStack {
            colorScheme == .dark ? Color(red: 0.10, green: 0.11, blue: 0.16) : Color(red: 0.93, green: 0.94, blue: 0.97)
            PastelLight()
        }
    }
}
