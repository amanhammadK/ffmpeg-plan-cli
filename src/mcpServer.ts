import { Server } from "@modelcontextprotocol/sdk/server/index.js";
import { run } from "./workflow.js";

export const server = new Server(
  { name: "video-transcoding-workflow", version: "1.0.0" },
  { capabilities: { tools: {} } }
);

server.setRequestHandler("list_tools", async () => ({
  tools: [
    {
      name: "transcode_video",
      description: "Transcode a video into multiple resolutions using ffmpeg",
      inputSchema: { type: "object", properties: {          inputPath: { type: "string", description: "Path to source video" },
          outputDir: { type: "string", description: "Output directory" },
      }, required: ["inputPath"] },
    },
  ],
}));

server.setRequestHandler("call_tool", async (request) => {
  const { name, arguments: args } = request.params;
  if (name === "transcode_video") {
    const result = await run(args);
    return { content: [{ type: "text", text: JSON.stringify(result, null, 2) }] };
  }
  throw new Error("Unknown tool");
});
