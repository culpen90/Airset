import Foundation

/// Runs one bounded lookup, draining stdout off the main thread so even a large JSON
/// reply cannot fill the pipe and stall the child. Replacing a lookup ends its process.
@MainActor
final class LookupProcess {
    private var active: Process?
    private var deadline: Task<Void, Never>?
    private var completion: ((Data?, String?) -> Void)?

    func run(_ arguments: [String], timeout: UInt64, then callback: @escaping (Data?, String?) -> Void) {
        cancel()
        let process = Process()
        let output = Pipe()
        let directory = Bundle.main.resourceURL!.appendingPathComponent("Resolver")
        process.executableURL = directory.appendingPathComponent("yt-dlp_macos")
        var options = ["--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-warnings",
                       "--socket-timeout", "8", "--retries", "0", "--extractor-retries", "0"]
        let runtime = directory.appendingPathComponent("qjs")
        if FileManager.default.isExecutableFile(atPath: runtime.path) {
            options += ["--js-runtimes", "quickjs:" + runtime.path]
        }
        process.arguments = options + arguments
        process.environment = ["PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8",
                               "TMPDIR": FileManager.default.temporaryDirectory.path]
        process.standardInput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.standardOutput = output
        do {
            try process.run()
            active = process
            completion = callback
            Task.detached { [weak self] in
                let bytes = output.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                let ok = process.terminationStatus == 0
                await self?.received(bytes, from: process, success: ok)
            }
            deadline = Task { @MainActor [weak self] in
                try? await Task.sleep(nanoseconds: timeout * 1_000_000_000)
                guard !Task.isCancelled, let self, self.active === process else { return }
                self.cancel(reason: "The provider took too long to respond. Please try again.")
            }
        } catch {
            callback(nil, "Airset could not start the lookup.")
        }
    }

    private func received(_ bytes: Data, from process: Process, success: Bool) {
        guard active === process else { return }
        if success { finish(bytes, nil) }
        else { finish(nil, "The provider could not return this request.") }
    }

    func cancel(reason: String = "The request was replaced.") {
        if let active, active.isRunning { active.terminate() }
        finish(nil, reason)
    }

    private func finish(_ data: Data?, _ error: String?) {
        deadline?.cancel()
        deadline = nil
        active = nil
        let callback = completion
        completion = nil
        callback?(data, error)
    }
}
