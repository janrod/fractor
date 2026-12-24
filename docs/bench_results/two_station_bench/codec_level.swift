// codec_level — read or set a CoreAudio device's OUTPUT level in dB, addressed by exact device NAME.
// Bench instrument (megatest block C drive step): changes the transmit drive of a radio codec
// mid-session without touching the macOS default device. Never mutes/unmutes.
//
//   swift codec_level.swift get "USB Audio Device"
//   swift codec_level.swift set "USB Audio Device" -30.0
//
// Exit codes: 0 ok, 2 usage, 3 device not found / ambiguous, 4 no dB volume control, 5 set failed / readback mismatch.
import CoreAudio
import Foundation

func deviceIDs() -> [AudioDeviceID] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                          mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr else { return [] }
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else { return [] }
    return ids
}

func name(_ id: AudioDeviceID) -> String {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioObjectPropertyName,
                                          mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var n: Unmanaged<CFString>? = nil
    var s = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(id, &addr, 0, nil, &s, &n) == noErr else { return "?" }
    return (n?.takeRetainedValue() as String?) ?? "?"
}

/// Output channels (elements) that expose a dB volume control. Element 0 = master, 1..N = channels.
func dbElements(_ id: AudioDeviceID) -> [UInt32] {
    (0...8).map { UInt32($0) }.filter { ch in
        var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyVolumeDecibels,
                                           mScope: kAudioObjectPropertyScopeOutput, mElement: ch)
        return AudioObjectHasProperty(id, &a)
    }
}

func getDB(_ id: AudioDeviceID, _ ch: UInt32) -> Float32? {
    var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyVolumeDecibels,
                                       mScope: kAudioObjectPropertyScopeOutput, mElement: ch)
    var v: Float32 = 0; var s = UInt32(4)
    return AudioObjectGetPropertyData(id, &a, 0, nil, &s, &v) == noErr ? v : nil
}

func setDB(_ id: AudioDeviceID, _ ch: UInt32, _ db: Float32) -> Bool {
    var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyVolumeDecibels,
                                       mScope: kAudioObjectPropertyScopeOutput, mElement: ch)
    var v = db
    return AudioObjectSetPropertyData(id, &a, 0, nil, UInt32(4), &v) == noErr
}

let args = CommandLine.arguments
guard args.count >= 3, ["get", "set"].contains(args[1]), args[1] == "get" || args.count == 4 else {
    FileHandle.standardError.write("usage: codec_level get NAME | set NAME DB\n".data(using: .utf8)!); exit(2)
}
let target = args[2]
let matches = deviceIDs().filter { name($0) == target && !dbElements($0).isEmpty }
guard matches.count == 1 else {
    FileHandle.standardError.write("device '\(target)' with an output dB control: found \(matches.count) (need exactly 1)\n".data(using: .utf8)!)
    exit(3)
}
let dev = matches[0]
let elems = dbElements(dev)
guard !elems.isEmpty else { exit(4) }

if args[1] == "set" {
    guard let want = Float32(args[3]) else { exit(2) }
    for ch in elems { if !setDB(dev, ch, want) { FileHandle.standardError.write("set failed on element \(ch)\n".data(using: .utf8)!); exit(5) } }
    // Read back: the device quantises (e.g. -11.996094 for -12); accept within 0.5 dB.
    for ch in elems {
        guard let got = getDB(dev, ch), abs(got - want) <= 0.5 else {
            FileHandle.standardError.write("readback mismatch on element \(ch): \(String(describing: getDB(dev, ch))) vs \(want)\n".data(using: .utf8)!); exit(5)
        }
    }
}
/// Output mute per element that exposes one (0 = unmuted, 1 = muted). A muted radio codec keys the
/// transmitter with no modulation and every software timing stamp still looks normal (2026-09-14 session 109).
func mutes(_ id: AudioDeviceID) -> [(UInt32, UInt32)] {
    (0...8).map { UInt32($0) }.compactMap { ch in
        var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyMute,
                                           mScope: kAudioObjectPropertyScopeOutput, mElement: ch)
        guard AudioObjectHasProperty(id, &a) else { return nil }
        var m: UInt32 = 0; var s = UInt32(4)
        return AudioObjectGetPropertyData(id, &a, 0, nil, &s, &m) == noErr ? (ch, m) : nil
    }
}

let levels = elems.map { ch in "ch\(ch)=\(getDB(dev, ch).map { String(format: "%.3f", $0) } ?? "nil")dB" }.joined(separator: " ")
let muteText = mutes(dev).map { "mute\($0.0)=\($0.1)" }.joined(separator: " ")
print("\(target) id=\(dev) \(levels)\(muteText.isEmpty ? " mute=unknown" : " " + muteText)")
exit(0)
