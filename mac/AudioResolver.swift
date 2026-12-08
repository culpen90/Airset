import Foundation
import WebKit

/// Trusted main-document bridges for audio lookup and YouTube search.
@MainActor
final class AudioResolver: NSObject, WKScriptMessageHandlerWithReply {
    private let identity: String
    private let audio = LookupProcess()
    private let search = LookupProcess()

    init(identity: String) { self.identity = identity }

    func install(in controller: WKUserContentController) {
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "resolveAudio")
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "searchYouTube")
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "resolveVideo")
        let script = """
            window.airsetResolveAudio = url => window.webkit.messageHandlers.resolveAudio.postMessage(url);
            window.airsetResolveVideo = url => window.webkit.messageHandlers.resolveVideo.postMessage(url);
            window.airsetSearchYouTube = query => window.webkit.messageHandlers.searchYouTube.postMessage(query);
            """
        controller.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage,
                               replyHandler: @escaping @MainActor @Sendable (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, message.frameInfo.securityOrigin.host == identity,
              let input = message.body as? String else {
            replyHandler(nil, "The request must come from the Airset library.")
            return
        }
        if message.name == "searchYouTube" {
            searchYouTube(input, reply: replyHandler)
            return
        }
        let video = message.name == "resolveVideo"
        guard video || message.name == "resolveAudio", let watch = Self.canonicalURL(input, forPlayback: true),
              !video || watch.hasPrefix("https://www.dailymotion.com/video/") else {
            replyHandler(nil, "Use a YouTube, Vimeo, or Dailymotion video link.")
            return
        }
        let format = video
            ? "best[height<=720][vcodec!=none][acodec!=none]/best[vcodec!=none][acodec!=none]"
            : "bestaudio[ext=m4a]/best[ext=mp4][acodec!=none]/bestaudio/best[acodec!=none]"
        audio.run(["--no-playlist", "--format", format, "--get-url", "--", watch], timeout: 40) { data, error in
            guard let data, data.count <= 32768,
                  let text = String(data: data, encoding: .utf8)?.trimmingCharacters(in: .whitespacesAndNewlines),
                  let url = URLComponents(string: text), url.scheme == "https",
                  url.host != nil, url.user == nil, url.password == nil else {
                replyHandler(nil, error ?? "This provider has no playable stream for this link.")
                return
            }
            replyHandler(text, nil)
        }
    }

    private func searchYouTube(_ input: String, reply: @escaping (Any?, String?) -> Void) {
        let query = input.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty, query.count <= 160, query.rangeOfCharacter(from: .controlCharacters) == nil else {
            reply(nil, "Enter a search of up to 160 characters.")
            return
        }
        search.run(["--flat-playlist", "--dump-single-json", "--", "ytsearch8:" + query], timeout: 35) { data, error in
            guard let data, data.count <= 4_000_000,
                  let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let rows = json["entries"] as? [[String: Any]] else {
                reply(nil, error ?? "YouTube search is unavailable.")
                return
            }
            let tracks: [[String: Any]] = rows.prefix(8).compactMap { row in
                guard let id = row["id"] as? String, id.range(of: "^[a-zA-Z0-9_-]{11}$", options: .regularExpression) != nil,
                      let title = row["title"] as? String else { return nil }
                return ["provider": "youtube", "id": id, "title": title,
                        "artist": row["channel"] as? String ?? row["uploader"] as? String ?? "YouTube",
                        "artwork": "https://i.ytimg.com/vi/" + id + "/mqdefault.jpg",
                        "duration": row["duration"] as? Double ?? 0]
            }
            reply(tracks, nil)
        }
    }

    func cancel() {
        audio.cancel()
        search.cancel()
    }

    static func canonicalURL(_ raw: String, forPlayback: Bool = false) -> String? {
        guard raw.utf8.count <= 2048, let url = URLComponents(string: raw), url.scheme == "https",
              let host = url.host?.lowercased(), url.port == nil || url.port == 443,
              url.user == nil, url.password == nil else { return nil }
        let parts = url.path.split(separator: "/").map(String.init)
        switch host {
        case "www.youtube.com", "youtube.com", "m.youtube.com", "youtu.be":
            let id: String?
            if host == "youtu.be" && parts.count == 1 { id = parts[0] }
            else if parts == ["watch"] { id = url.queryItems?.first(where: { $0.name == "v" })?.value }
            else if parts.count == 2 && ["shorts", "live", "embed"].contains(parts[0]) { id = parts[1] }
            else { return nil }
            guard let id, id.range(of: "^[a-zA-Z0-9_-]{11}$", options: .regularExpression) != nil else { return nil }
            return "https://www.youtube.com/watch?v=" + id
        case "vimeo.com", "www.vimeo.com", "player.vimeo.com":
            let videoParts = parts.first == "video" ? Array(parts.dropFirst()) : parts
            guard (1...2).contains(videoParts.count), let id = videoParts.first,
                  id.range(of: "^[0-9]{1,14}$", options: .regularExpression) != nil else { return nil }
            let hash = videoParts.count == 2 ? videoParts[1] : url.queryItems?.first(where: { $0.name == "h" })?.value
            let page = (forPlayback ? "https://player.vimeo.com/video/" : "https://vimeo.com/") + id
            guard let hash else { return page }
            guard hash.range(of: "^[a-zA-Z0-9]{6,32}$", options: .regularExpression) != nil else { return nil }
            return page + (forPlayback ? "?h=" : "/") + hash
        case "www.dailymotion.com", "dailymotion.com", "dai.ly":
            guard (host == "dai.ly" && parts.count == 1) || (parts.count == 2 && parts[0] == "video"),
                  let id = parts.last?.split(separator: "_").first,
                  String(id).range(of: "^[a-zA-Z0-9]{2,12}$", options: .regularExpression) != nil else { return nil }
            return "https://www.dailymotion.com/video/" + id
        default: return nil
        }
    }
}
