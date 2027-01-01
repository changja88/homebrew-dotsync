import Foundation

public enum UsageTier: Sendable {
    case low, mid, high
}

/// The Korean texts the widget and the window show.
public enum UsageText {
    /// "3시간 9분 후 초기화", "4일 23시간 후 초기화", "12분 후 초기화",
    /// "초기화됨" once the time passed, "—" without a reset time.
    public static func remaining(until reset: Date?, now: Date) -> String {
        guard let reset else { return "—" }
        guard let span = span(until: reset, now: now) else { return "초기화됨" }
        return "\(span) 후 초기화"
    }

    /// "10/7(수) 09:00 초기화" — a used-up week shows only when it resets; its
    /// row is tinted red to say it's used up.
    public static func fullWeek(reset: Date, timeZone: TimeZone = .current) -> String {
        "\(resetDate(reset, timeZone: timeZone)) 초기화"
    }

    /// "10/7(수) 09:00". Rounds to the nearest minute: Claude reports resets
    /// like 08:59:59.85, which people read as 09:00.
    public static func resetDate(_ date: Date, timeZone: TimeZone = .current) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ko_KR")
        formatter.timeZone = timeZone
        formatter.dateFormat = "M/d(E) HH:mm"
        let minute = (date.timeIntervalSince1970 / 60).rounded() * 60
        return formatter.string(from: Date(timeIntervalSince1970: minute))
    }

    /// When `window` resets, as `resetDate`; "—" when that is unknown.
    public static func resetDate(of window: UsageWindow?, timeZone: TimeZone = .current) -> String {
        window?.resetsAt.map { resetDate($0, timeZone: timeZone) } ?? "—"
    }

    /// What the list's sort button says; its menu shortens the reset orders,
    /// which stand under a "초기화 날짜" title there.
    public static func sortTitle(_ sort: UsageSort) -> String {
        switch sort {
        case .mostLeft: "많이 남은순"
        case .leastLeft: "적게 남은순"
        case .resetSoonest: "초기화 빠른순"
        case .resetLatest: "초기화 느린순"
        }
    }

    /// From when a widget warns about a login, as Claude Code itself does.
    public static let loginWarningSpan: TimeInterval = 3 * 86_400

    public static func loginExpiresSoon(_ date: Date?, now: Date) -> Bool {
        guard let date else { return false }
        return date.timeIntervalSince(now) <= loginWarningSpan
    }

    public static func loginExpired(_ date: Date?, now: Date) -> Bool {
        guard let date else { return false }
        return date <= now
    }

    /// "16일 남음", rounded up as Claude Code's warning does; "5시간 남음" in the
    /// last day; "만료됨" after it; "—" when unknown.
    public static func loginLeft(_ date: Date?, now: Date) -> String {
        guard let date else { return "—" }
        let left = date.timeIntervalSince(now)
        if left <= 0 { return "만료됨" }
        if left < 86_400 { return "\(Int((left / 3_600).rounded(.up)))시간 남음" }
        return "\(Int((left / 86_400).rounded(.up)))일 남음"
    }

    public static func loginDate(_ date: Date?, timeZone: TimeZone = .current) -> String {
        date.map { resetDate($0, timeZone: timeZone) } ?? "—"
    }

    /// "방금", "3분 전", "2시간 전", "1일 전"; "갱신 전" before the first refresh.
    public static func ago(_ date: Date?, now: Date) -> String {
        guard let date else { return "갱신 전" }
        let seconds = max(0, now.timeIntervalSince(date))
        if seconds < 60 { return "방금" }
        if seconds < 3600 { return "\(Int(seconds / 60))분 전" }
        if seconds < 86_400 { return "\(Int(seconds / 3600))시간 전" }
        return "\(Int(seconds / 86_400))일 전"
    }

    /// What the widget header says: 조회 중… while a refresh runs, 갱신 실패
    /// after a failed one, otherwise how long ago the values were read.
    public enum UpdateStatus: Equatable, Sendable {
        case refreshing, failed, never
        case fetched(Date)
    }

    /// `live`: given where the header sits over the in-use card alone, whose
    /// numbers then come from Claude's status line when that is newer than
    /// the last refresh, failed or not.
    public static func updateStatus(_ file: UsageFile, live: LiveUsage? = nil, now: Date) -> UpdateStatus {
        if file.isRefreshing(at: now) { return .refreshing }
        if let live, UsageMerge.liveMatchesActive(file, live), live.updatedAt > file.fetchedAt ?? .distantPast {
            return .fetched(live.updatedAt)
        }
        if file.lastError != nil { return .failed }
        guard let fetchedAt = file.fetchedAt else { return .never }
        return .fetched(fetchedAt)
    }

    /// One header over several tools: a refresh or a failure of any of them,
    /// otherwise the time of the oldest numbers, so none reads as newer than
    /// it is.
    public static func updateStatus(over statuses: [UpdateStatus]) -> UpdateStatus {
        if statuses.contains(.refreshing) { return .refreshing }
        if statuses.contains(.failed) { return .failed }
        let times = statuses.compactMap { status -> Date? in
            if case .fetched(let at) = status { at } else { nil }
        }
        return times.min().map(UpdateStatus.fetched) ?? .never
    }

    /// A window's reset as the widget counts down to it.
    public enum Countdown: Equatable, Sendable {
        case unknown, passed
        case until(Date)
    }

    public static func countdown(to reset: Date?, now: Date) -> Countdown {
        guard let reset else { return .unknown }
        return reset > now ? .until(reset) : .passed
    }

    /// Weekly use at 98 % or more, until its reset passes: the row shows only
    /// when it resets.
    public static func isFull(_ week: UsageWindow?, now: Date) -> Bool {
        guard let week, week.percent >= 98 else { return false }
        guard let reset = week.resetsAt else { return true }
        return reset > now
    }

    /// The window's reset time passed, so its percent is out of date.
    public static func isReset(_ window: UsageWindow?, now: Date) -> Bool {
        guard let reset = window?.resetsAt else { return false }
        return reset <= now
    }

    public static func tier(_ percent: Int) -> UsageTier {
        if percent >= 85 { return .high }
        if percent >= 60 { return .mid }
        return .low
    }

    /// "4일 23시간", "3시간 9분", "3시간", "12분"; nil once `reset` passed.
    /// Minutes round up, so a reset 30 s away still reads "1분".
    static func span(until reset: Date, now: Date) -> String? {
        let seconds = reset.timeIntervalSince(now)
        guard seconds > 0 else { return nil }
        let minutes = Int((seconds / 60).rounded(.up))
        let days = minutes / 1440
        let hours = (minutes % 1440) / 60
        let rest = minutes % 60
        if days > 0 { return hours > 0 ? "\(days)일 \(hours)시간" : "\(days)일" }
        if hours > 0 { return rest > 0 ? "\(hours)시간 \(rest)분" : "\(hours)시간" }
        return "\(rest)분"
    }
}
