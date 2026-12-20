import assert from "node:assert/strict";
import test from "node:test";

import {
  appendTranscript,
  collectTranscript,
  speechErrorMessage,
  supportsSpeechInput,
  supportsSpeechOutput,
  toSpeakableText,
} from "../src/lib/interviewVoice.mts";

test("speech capability checks require the corresponding browser APIs", () => {
  const synth = { speak() {}, cancel() {} };
  assert.equal(
    supportsSpeechOutput({ speechSynthesis: synth, SpeechSynthesisUtterance: function () {} }),
    true,
  );
  assert.equal(supportsSpeechOutput({ speechSynthesis: synth }), false);
  assert.equal(supportsSpeechOutput(null), false);
  assert.equal(supportsSpeechInput({ SpeechRecognition: function () {} }), true);
  assert.equal(supportsSpeechInput({ webkitSpeechRecognition: function () {} }), true);
  assert.equal(supportsSpeechInput({ SpeechRecognition: {} }), false);
  assert.equal(supportsSpeechInput(null), false);
});

test("toSpeakableText strips markdown and voices score and section labels", () => {
  const content = [
    "**Final Feedback Report**",
    "",
    "[Score: 4/5]",
    "Strengths: 表达**清晰**，例子具体",
    "Improvements: 补充 `metrics` [链接](https://example.com)",
    "Question 2: 如何设计缓存？",
    "---",
    "- **重点** 继续练习",
  ].join("\n");

  assert.equal(
    toSpeakableText(content),
    "面试反馈报告 得分 4 分，满分 5 分。 优点：表达清晰，例子具体 " +
      "改进建议：补充 metrics 链接 问题 2：如何设计缓存？ 重点 继续练习",
  );
  assert.equal(toSpeakableText("   "), "");
});

test("appendTranscript keeps word boundaries while gluing CJK and punctuation", () => {
  assert.equal(appendTranscript("", "  你好  "), "你好");
  assert.equal(appendTranscript("已有内容", "   "), "已有内容");
  assert.equal(appendTranscript("Hello", "world"), "Hello world");
  assert.equal(appendTranscript("你好", "世界"), "你好世界");
  assert.equal(appendTranscript("首先，", "其次"), "首先，其次");
  assert.equal(appendTranscript("第一行\n", "第二行"), "第一行\n第二行");
  assert.equal(appendTranscript("hello ", "world"), "hello world");
});

test("collectTranscript separates final and interim results from the event list", () => {
  assert.deepEqual(
    collectTranscript([
      { isFinal: true, 0: { transcript: "第一段" } },
      { isFinal: false, 0: { transcript: "第二" } },
      { isFinal: true, 0: { transcript: "，第三段" } },
    ]),
    { finalText: "第一段，第三段", interimText: "第二" },
  );
});

test("speechErrorMessage maps browser errors and keeps unknown codes visible", () => {
  assert.match(speechErrorMessage("not-allowed"), /麦克风权限/);
  assert.match(speechErrorMessage("no-speech"), /没有听到语音/);
  assert.match(speechErrorMessage("network"), /网络/);
  assert.equal(speechErrorMessage("aborted"), "");
  assert.equal(speechErrorMessage("weird"), "语音识别失败（weird）");
});
