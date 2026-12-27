// Receive one to eight PNGs as a JSON array of Data. Never open a path supplied
// by a client. Coordinates use a top-left origin, like the Python frame checks.
import Foundation
import Vision

struct Box: Encodable {
    let rect: [Double]
    let text: String?
    let confidence: Float

    init(_ observation: VNDetectedObjectObservation, _ candidate: VNRecognizedText? = nil) {
        let b = observation.boundingBox
        rect = [b.minX, 1 - b.maxY, b.width, b.height].map { (Double($0) * 10000).rounded() / 10000 }
        text = candidate.map { String($0.string.prefix(120)) }
        confidence = candidate?.confidence ?? observation.confidence
    }
}

struct Observation: Encodable {
    var words: [Box] = []
    var faces: [Box] = []
    var unavailable = false
}

func inspect(_ frame: Data) -> Observation {
    let words = VNRecognizeTextRequest()
    words.recognitionLevel = .accurate
    words.usesLanguageCorrection = false
    words.recognitionLanguages = ["zh-Hans", "en-US"]
    let faces = VNDetectFaceRectanglesRequest()
    do {
        try VNImageRequestHandler(data: frame, options: [:]).perform([words, faces])
        var result = Observation()
        result.words = (words.results ?? []).prefix(64).compactMap { observation in
            observation.topCandidates(1).first.map { Box(observation, $0) }
        }
        result.faces = (faces.results ?? []).prefix(12).map { Box($0) }
        return result
    } catch {
        return Observation(unavailable: true)
    }
}

let input = FileHandle.standardInput.readDataToEndOfFile()
let frames = try JSONDecoder().decode([Data].self, from: input)
guard (1...8).contains(frames.count) else { exit(2) }
let diagnostics = frames.map { frame in autoreleasepool { inspect(frame) } }
FileHandle.standardOutput.write(try JSONEncoder().encode(diagnostics))
