import { probe, transcodeAll } from "./activities/index.js";

export async function run(args: any): Promise<any> {
  const meta = await probe(args.inputPath);
  const outputs = await transcodeAll(args.inputPath, args.outputDir);
  return { input: args.inputPath, meta, outputs };
}
