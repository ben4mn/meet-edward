import Foundation
import UserNotifications

/// Native notifications, through UNUserNotificationCenter, so the system
/// applies the owner's Focus to them. `.timeSensitive` only when the backend
/// marked the notification so (what it already exempts from quiet hours);
/// the `screen` tool never does.
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    /// A notification was clicked: its link, text and title.
    var onOpen: (String?, String?, String?) -> Void = { _, _, _ in }

    func start() {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert, .sound]) { _, _ in }
    }

    func post(title: String, body: String, timeSensitive: Bool, url: String? = nil, silent: Bool = false) async -> (ok: Bool, detail: String) {
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        guard settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional else {
            return (false, "notifications are off for Edward for Mac")
        }
        let content = UNMutableNotificationContent()
        content.title = title.isEmpty ? "Edward" : title
        content.body = body
        content.sound = silent ? nil : .default
        content.userInfo = ["url": url ?? "", "text": body, "heading": title]
        content.interruptionLevel = timeSensitive ? .timeSensitive : .active
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        do {
            try await UNUserNotificationCenter.current().add(request)
            return (true, "")
        } catch {
            return (false, "the notification failed: \(error.localizedDescription)")
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        let info = response.notification.request.content.userInfo
        let url = (info["url"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        let text = info["text"] as? String, heading = info["heading"] as? String
        await MainActor.run { onOpen(url, text, heading) }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }
}
