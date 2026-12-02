// Read text from images with Apple's built-in Vision framework (macOS only).
//
// Usage:
//   swift scripts/vision_ocr.swift [--no-correction] image1.png image2.png ...
//
// Prints one JSON object per image:
//   {"path": "...", "text": "...", "confidence": 0.93}
//
// --no-correction turns off Vision's dictionary-based language correction,
// which can "fix" names, IDs and emails into the wrong words.

import Foundation
import ImageIO
import Vision

var useCorrection = true
var paths: [String] = []
for arg in CommandLine.arguments.dropFirst() {
    if arg == "--no-correction" { useCorrection = false } else { paths.append(arg) }
}

func emit(_ object: [String: Any]) {
    let data = try! JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
    print(String(data: data, encoding: .utf8)!)
}

for path in paths {
    let url = URL(fileURLWithPath: path) as CFURL
    guard let source = CGImageSourceCreateWithURL(url, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
        emit(["path": path, "text": "", "confidence": 0, "error": "could not load image"])
        continue
    }

    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate          // slower, better than .fast
    request.usesLanguageCorrection = useCorrection
    request.recognitionLanguages = ["en-US"]

    do {
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
    } catch {
        emit(["path": path, "text": "", "confidence": 0, "error": "\(error)"])
        continue
    }

    // Vision may return several pieces of text; join them left to right.
    let pieces = (request.results ?? [])
        .sorted { $0.boundingBox.minX < $1.boundingBox.minX }
        .compactMap { $0.topCandidates(1).first }
    let text = pieces.map { $0.string }.joined(separator: " ")
    let confidence = pieces.isEmpty ? 0 : pieces.map { Double($0.confidence) }.reduce(0, +) / Double(pieces.count)
    emit(["path": path, "text": text, "confidence": (confidence * 100).rounded() / 100])
}
