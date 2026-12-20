export interface SpeechRecognitionAlternativeLike {
  transcript?: string;
}

export interface SpeechRecognitionResultLike {
  isFinal?: boolean;
  0?: SpeechRecognitionAlternativeLike;
}

export function supportsSpeechOutput(scope: unknown = globalThis): boolean {
  const candidate = scope as {
    speechSynthesis?: { speak?: unknown; cancel?: unknown };
    SpeechSynthesisUtterance?: unknown;
  } | null;
  return Boolean(
    candidate &&
      typeof candidate.speechSynthesis?.speak === "function" &&
      typeof candidate.speechSynthesis?.cancel === "function" &&
      typeof candidate.SpeechSynthesisUtterance === "function",
  );
}

export function supportsSpeechInput(scope: unknown = globalThis): boolean {
  const candidate = scope as {
    SpeechRecognition?: unknown;
    webkitSpeechRecognition?: unknown;
  } | null;
  if (!candidate) return false;
  return (
    typeof candidate.SpeechRecognition === "function" ||
    typeof candidate.webkitSpeechRecognition === "function"
  );
}

export function toSpeakableText(content: string): string {
  const lines = content
    .split(/\r?\n/)
    .map((line) => {
      let text = line.trim();
      if (!text || /^[-*_]{3,}$/.test(text)) return "";
      text = text
        .replace(/^#{1,6}\s*/, "")
        .replace(/^[-*+]\s+/, "")
        .replace(/\*\*([^*]+)\*\*/g, "$1")
        .replace(/__([^_]+)__/g, "$1");
      text = text
        .replace(/\[(?:Score|Last question score):\s*(\d)\/5\]/gi, "得分 $1 分，满分 5 分。")
        .replace(/^Question\s+(\d+):\s*/i, "问题 $1：")
        .replace(/^Strengths?:\s*/i, "优点：")
        .replace(/^Improvements?:\s*/i, "改进建议：")
        .replace(/^Final Feedback Report\s*$/i, "面试反馈报告")
        .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
        .replace(/`([^`]*)`/g, "$1");
      return text.trim();
    })
    .filter(Boolean);
  return lines.join(" ").replace(/\s+/g, " ").trim();
}

export function appendTranscript(base: string, addition: string): string {
  const extra = addition.trim();
  if (!extra) return base;
  if (!base.trim()) return extra;
  if (/\s$/.test(base)) return base + extra;
  const head = base.trimEnd();
  const last = head.slice(-1);
  const first = extra[0];
  const cjk = /[　-鿿豈-﫿]/;
  const punctuation = /[，。！？；：、,.!?;:]/;
  const glue =
    (cjk.test(last) && cjk.test(first)) || punctuation.test(last) || punctuation.test(first);
  return `${head}${glue ? "" : " "}${extra}`;
}

export function collectTranscript(results: ArrayLike<SpeechRecognitionResultLike>): {
  finalText: string;
  interimText: string;
} {
  let finalText = "";
  let interimText = "";
  for (let index = 0; index < results.length; index += 1) {
    const result = results[index];
    if (!result) continue;
    const transcript = result[0]?.transcript ?? "";
    if (result.isFinal) finalText += transcript;
    else interimText += transcript;
  }
  return { finalText, interimText };
}

const SPEECH_ERROR_MESSAGES: Record<string, string> = {
  "not-allowed": "浏览器没有麦克风权限，请在地址栏允许后重试。",
  "service-not-allowed": "当前浏览器不允许使用语音识别服务。",
  "no-speech": "没有听到语音，请靠近麦克风再试一次。",
  "audio-capture": "没有检测到可用的麦克风。",
  network: "语音识别网络不可用，请检查网络后重试。",
  "language-not-supported": "当前浏览器不支持中文语音识别。",
  aborted: "",
};

export function speechErrorMessage(code: string): string {
  return SPEECH_ERROR_MESSAGES[code] ?? `语音识别失败（${code}）`;
}
