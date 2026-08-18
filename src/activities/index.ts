import { execFile } from "child_process";
import { promisify } from "util";
import { mkdtempSync } from "fs";
import { tmpdir } from "os";
import { join } from "path";
const execFileP = promisify(execFile);

export async function probe(inputPath: string): Promise<{ duration?: string; codec?: string }> {
  try {
    const { stdout } = await execFileP("ffprobe", ["-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", inputPath]);
    return { duration: stdout.trim() };
  } catch {
    return {};
  }
}

export async function transcode(inputPath: string, outputDir: string, height: number): Promise<string> {
  const out = join(outputDir, `out_${height}p.mp4`);
  try {
    await execFileP("ffmpeg", ["-y", "-i", inputPath, "-vf", `scale=-2:${height}`, "-c:a", "aac", "-b:a", "128k", out], { timeout: 120000 });
    return out;
  } catch (e: any) {
    return `transcode:${height}p:skipped (${e.message})`;
  }
}

export async function transcodeAll(inputPath: string, outputDir: string): Promise<string[]> {
  const dir = outputDir || mkdtempSync(join(tmpdir(), "transcode-"));
  const heights = [360, 720, 1080];
  const results: string[] = [];
  for (const h of heights) results.push(await transcode(inputPath, dir, h));
  return results;
}
