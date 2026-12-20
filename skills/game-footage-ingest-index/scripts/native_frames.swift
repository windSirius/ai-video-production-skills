import Foundation
import AVFoundation
import ImageIO
import UniformTypeIdentifiers
struct Job: Decodable {let id:String;let source:String;let time:Double;let width:Int}
func extractAll() async throws {
  let args=CommandLine.arguments; guard args.count == 4 else {throw NSError(domain:"usage: native_frames jobs.json output_dir result.json",code:2)}
  let jobs=try JSONDecoder().decode([Job].self,from:Data(contentsOf:URL(fileURLWithPath:args[1])))
  let output=URL(fileURLWithPath:args[2]);try FileManager.default.createDirectory(at:output,withIntermediateDirectories:true)
  let start=Date();var rows:[[String:Any]]=[]
  for source in Set(jobs.map{$0.source}).sorted() {
   let asset=AVURLAsset(url:URL(fileURLWithPath:source));let generator=AVAssetImageGenerator(asset:asset)
   generator.appliesPreferredTrackTransform=true
   generator.requestedTimeToleranceBefore = .zero;generator.requestedTimeToleranceAfter = .zero
   let subset=jobs.filter{$0.source==source}
   for width in Set(subset.map{$0.width}).sorted() {
    generator.maximumSize=CGSize(width:width,height:width)
    let group=subset.filter{$0.width==width}.sorted{$0.time<$1.time}
    let times=group.map{CMTime(seconds:$0.time,preferredTimescale:1000000)}
    for await item in generator.images(for:times) {
     let req=item.requestedTime.seconds
     guard let job=group.first(where:{abs($0.time-req)<0.000002}) else {throw NSError(domain:"unmatched time",code:3)}
     do {
      let image=try item.image;let actual=try item.actualTime;let dest=output.appendingPathComponent(job.id+".jpg")
      guard !FileManager.default.fileExists(atPath:dest.path),let writer=CGImageDestinationCreateWithURL(dest as CFURL,UTType.jpeg.identifier as CFString,1,nil) else {throw NSError(domain:"duplicate or unwritable output",code:4)}
      CGImageDestinationAddImage(writer,image,[kCGImageDestinationLossyCompressionQuality:0.94] as CFDictionary)
      guard CGImageDestinationFinalize(writer) else {throw NSError(domain:"image write failed",code:5)}
      rows.append(["id":job.id,"path":dest.path,"requested_seconds":req,"source_seconds":actual.seconds,"pts_value":actual.value,"pts_timescale":actual.timescale,"width":image.width,"height":image.height])
     } catch {rows.append(["id":job.id,"error":String(describing:error)])}
    }
   }
  }
  let result:[String:Any]=["frames":rows,"native_seconds":Date().timeIntervalSince(start),"api":"AVAssetImageGenerator.images(for:), zero tolerance","hardware_decode_verified":false]
  try JSONSerialization.data(withJSONObject:result,options:[.prettyPrinted,.sortedKeys]).write(to:URL(fileURLWithPath:args[3]))
}
try await extractAll()
