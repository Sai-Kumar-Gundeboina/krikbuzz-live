import test from "node:test";
import assert from "node:assert/strict";
import {
  readRecognitionResult,
  recognitionConstructor,
} from "../src/useVoice.ts";

function result(transcript, isFinal) {
  return Object.assign([{ transcript }], { isFinal });
}

test("interim speech previews the question without submitting it", () => {
  assert.deepEqual(
    readRecognitionResult({
      resultIndex: 0,
      results: [result("Who scored", false)],
    }),
    {
      preview: "Who scored",
      question: "",
    },
  );
});

test("final speech yields the grounded Ask the Match question", () => {
  assert.deepEqual(
    readRecognitionResult({
      resultIndex: 0,
      results: [result(" Who scored more than 20? ", true)],
    }),
    {
      preview: "Who scored more than 20?",
      question: "Who scored more than 20?",
    },
  );
  assert.equal(
    readRecognitionResult({
      resultIndex: 0,
      results: [result("x".repeat(600), true)],
    }).question.length,
    500,
  );
});

test("standard, prefixed and unsupported browser recognition are detected", () => {
  class Standard {}
  class Prefixed {}
  assert.equal(
    recognitionConstructor({
      SpeechRecognition: Standard,
      webkitSpeechRecognition: Prefixed,
    }),
    Standard,
  );
  assert.equal(
    recognitionConstructor({ webkitSpeechRecognition: Prefixed }),
    Prefixed,
  );
  assert.equal(recognitionConstructor({}), undefined);
});
