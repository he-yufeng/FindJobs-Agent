import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Dispatch, SetStateAction } from "react";
import {
  appendTranscript,
  collectTranscript,
  speechErrorMessage,
  supportsSpeechInput,
  supportsSpeechOutput,
  toSpeakableText,
} from "./interviewVoice.mts";

interface SpeechRecognitionResultEventLike {
  results: ArrayLike<{
    isFinal?: boolean;
    0?: { transcript?: string };
  }>;
}

interface SpeechRecognitionErrorEventLike {
  error?: string;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onresult: ((event: SpeechRecognitionResultEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

export function useInterviewVoice(
  inputValue: string,
  setInputValue: Dispatch<SetStateAction<string>>,
) {
  const [outputSupported] = useState(
    () => typeof window !== "undefined" && supportsSpeechOutput(window),
  );
  const [inputSupported] = useState(
    () => typeof window !== "undefined" && supportsSpeechInput(window),
  );
  const [autoRead, setAutoRead] = useState(false);
  const [listening, setListening] = useState(false);
  const [speechError, setSpeechError] = useState("");
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const baseTextRef = useRef("");
  const activeRef = useRef(true);

  const recognitionConstructor = useMemo<SpeechRecognitionConstructor | null>(() => {
    if (typeof window === "undefined") return null;
    const scope = window as unknown as {
      SpeechRecognition?: SpeechRecognitionConstructor;
      webkitSpeechRecognition?: SpeechRecognitionConstructor;
    };
    return scope.SpeechRecognition ?? scope.webkitSpeechRecognition ?? null;
  }, []);

  const stopSpeaking = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, []);

  const stopListening = useCallback(() => {
    const recognition = recognitionRef.current;
    if (!recognition) return;
    try {
      recognition.stop();
    } catch {
      recognitionRef.current = null;
      setListening(false);
    }
  }, []);

  const clearSpeechError = useCallback(() => setSpeechError(""), []);

  const speakText = useCallback(
    (content: string) => {
      if (!outputSupported) return;
      const text = toSpeakableText(content);
      if (!text) return;
      stopSpeaking();
      const utterance = new window.SpeechSynthesisUtterance(text);
      utterance.lang = "zh-CN";
      utterance.rate = 1.05;
      window.speechSynthesis.speak(utterance);
    },
    [outputSupported, stopSpeaking],
  );

  const toggleAutoRead = useCallback(() => {
    if (!outputSupported) return;
    setAutoRead((previous) => {
      const next = !previous;
      if (!next) stopSpeaking();
      return next;
    });
  }, [outputSupported, stopSpeaking]);

  const toggleListening = useCallback(() => {
    if (listening) {
      stopListening();
      return;
    }
    if (!inputSupported || !recognitionConstructor) {
      setSpeechError("当前浏览器不支持语音输入，请使用 Chrome 或 Edge。");
      return;
    }
    stopSpeaking();
    setSpeechError("");
    const recognition = new recognitionConstructor();
    recognition.lang = "zh-CN";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.onresult = (event) => {
      if (!activeRef.current) return;
      const { finalText, interimText } = collectTranscript(event.results);
      setInputValue(appendTranscript(baseTextRef.current, `${finalText}${interimText}`));
    };
    recognition.onerror = (event) => {
      if (!activeRef.current) return;
      const message = speechErrorMessage(event.error ?? "unknown");
      if (message) setSpeechError(message);
    };
    recognition.onend = () => {
      if (recognitionRef.current === recognition) recognitionRef.current = null;
      if (activeRef.current) setListening(false);
    };
    baseTextRef.current = inputValue;
    try {
      recognition.start();
      recognitionRef.current = recognition;
      setListening(true);
    } catch {
      recognitionRef.current = null;
      setListening(false);
      setSpeechError("无法启动语音输入，请稍后重试。");
    }
  }, [inputSupported, inputValue, listening, recognitionConstructor, setInputValue, stopListening, stopSpeaking]);

  useEffect(() => {
    activeRef.current = true;
    return () => {
      activeRef.current = false;
      const recognition = recognitionRef.current;
      recognitionRef.current = null;
      if (recognition) {
        try {
          recognition.abort();
        } catch {
          // recognition was already closing
        }
      }
      stopSpeaking();
    };
  }, [stopSpeaking]);

  return {
    outputSupported,
    inputSupported,
    autoRead,
    listening,
    speechError,
    toggleAutoRead,
    toggleListening,
    stopListening,
    stopSpeaking,
    speakText,
    clearSpeechError,
  };
}
