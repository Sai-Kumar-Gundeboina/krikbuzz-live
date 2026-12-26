import { useEffect, useRef, useState } from "react";

type RecognitionResult = ArrayLike<{ transcript: string }> & {
  isFinal: boolean;
};

type RecognitionEvent = {
  resultIndex: number;
  results: ArrayLike<RecognitionResult>;
};

interface BrowserRecognition {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  onstart: (() => void) | null;
  onresult: ((event: RecognitionEvent) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

type RecognitionConstructor = new () => BrowserRecognition;
type RecognitionWindow = Window & {
  SpeechRecognition?: RecognitionConstructor;
  webkitSpeechRecognition?: RecognitionConstructor;
};

type MicState = "idle" | "starting" | "listening" | "finishing";

export function recognitionConstructor(
  browser = window as RecognitionWindow,
): RecognitionConstructor | undefined {
  return browser.SpeechRecognition || browser.webkitSpeechRecognition;
}

export function readRecognitionResult(event: RecognitionEvent) {
  let finalText = "";
  let preview = "";
  for (let index = 0; index < event.results.length; index++) {
    const result = event.results[index];
    const text = result[0]?.transcript || "";
    preview += ` ${text}`;
    if (result.isFinal) finalText += ` ${text}`;
  }
  return {
    preview: preview.trim().slice(0, 500),
    question: finalText.trim().slice(0, 500),
  };
}

function recognitionError(code: string): string {
  if (code === "not-allowed" || code === "service-not-allowed") {
    return "Microphone access was denied. Allow it in your browser or type your question.";
  }
  if (code === "no-speech")
    return "No speech detected. Try again or type your question.";
  if (code === "audio-capture")
    return "No microphone is available. Check your device and try again.";
  if (code === "network")
    return "Speech recognition could not connect. Try again or type your question.";
  return "Voice recognition is unavailable right now. You can still type your question.";
}

export function useVoiceInput() {
  const [state, setState] = useState<MicState>("idle");
  const [transcript, setTranscript] = useState("");
  const [error, setError] = useState("");
  const active = useRef<BrowserRecognition | null>(null);
  const timeout = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const supported = Boolean(recognitionConstructor());

  function release(recognition: BrowserRecognition) {
    if (active.current !== recognition) return false;
    active.current = null;
    clearTimeout(timeout.current);
    setState("idle");
    return true;
  }

  function cancel() {
    const recognition = active.current;
    if (recognition && release(recognition)) {
      try {
        recognition.abort();
      } catch {
        /* The browser may have already ended recognition. */
      }
    }
    setError("");
  }

  function stop() {
    const recognition = active.current;
    if (!recognition) return;
    setState("finishing");
    try {
      recognition.stop();
    } catch {
      if (release(recognition)) recognition.abort();
    }
  }

  function start(onQuestion: (question: string) => void) {
    const Constructor = recognitionConstructor();
    if (!Constructor || active.current) return;
    let recognition: BrowserRecognition;
    try {
      recognition = new Constructor();
    } catch {
      setError("Voice recognition is unavailable in this browser.");
      return;
    }
    recognition.lang = "en-IN";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    active.current = recognition;
    setState("starting");
    setError("");
    setTranscript("");

    recognition.onstart = () => {
      if (active.current === recognition) setState("listening");
    };
    recognition.onresult = (event) => {
      if (active.current !== recognition) return;
      const { preview, question } = readRecognitionResult(event);
      setTranscript(preview);
      if (question && release(recognition)) {
        try {
          recognition.abort();
        } catch {
          /* Recognition already ended. */
        }
        onQuestion(question);
      }
    };
    recognition.onerror = (event) => {
      if (!release(recognition)) return;
      if (event.error !== "aborted") setError(recognitionError(event.error));
    };
    recognition.onend = () => {
      if (release(recognition))
        setError(
          "No complete question was heard. Try again or type your question.",
        );
    };
    timeout.current = setTimeout(() => {
      if (release(recognition)) {
        recognition.abort();
        setError("Voice capture timed out. Tap the microphone to try again.");
      }
    }, 25000);
    try {
      recognition.start();
    } catch {
      release(recognition);
      setError(
        "Could not start the microphone. Check your browser permissions.",
      );
    }
  }

  useEffect(() => {
    function hidden() {
      if (document.hidden && active.current) {
        const recognition = active.current;
        active.current = null;
        clearTimeout(timeout.current);
        recognition.abort();
        setState("idle");
      }
    }
    document.addEventListener("visibilitychange", hidden);
    return () => {
      document.removeEventListener("visibilitychange", hidden);
      clearTimeout(timeout.current);
      const recognition = active.current;
      active.current = null;
      recognition?.abort();
    };
  }, []);

  return { supported, state, transcript, error, start, stop, cancel };
}

export function useVoiceOutput() {
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState("");
  const utterance = useRef<SpeechSynthesisUtterance | null>(null);
  const supported =
    "speechSynthesis" in window && "SpeechSynthesisUtterance" in window;

  function stop() {
    if (utterance.current) {
      utterance.current = null;
      window.speechSynthesis.cancel();
    }
    setSpeaking(false);
    setError("");
  }

  function play(text: string) {
    if (!supported || !text.trim()) return;
    stop();
    setError("");
    const next = new SpeechSynthesisUtterance(text);
    next.lang = "en-IN";
    next.rate = 1;
    utterance.current = next;
    next.onend = () => {
      if (utterance.current === next) {
        utterance.current = null;
        setSpeaking(false);
      }
    };
    next.onerror = () => {
      if (utterance.current === next) {
        utterance.current = null;
        setSpeaking(false);
        setError(
          "The audio answer could not be played. You can read the result below.",
        );
      }
    };
    try {
      setSpeaking(true);
      window.speechSynthesis.speak(next);
    } catch {
      utterance.current = null;
      setSpeaking(false);
      setError("The audio answer could not be played.");
    }
  }

  useEffect(
    () => () => {
      if (utterance.current) {
        utterance.current = null;
        window.speechSynthesis.cancel();
      }
    },
    [],
  );

  return { supported, speaking, error, play, stop };
}
