// A second check on shipped text, including generated files outside git.
// No exemptions. Report only the source location, never the matched bytes.
const credential = [
  /-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----/,
  /\bBearer\s+[\w.~+/-]{20,}/i,
  /\b(?:gh[pousr]_|github_pat_)[\w]{30,}/,
  /\b(?:setup[_-]?token|device[_-]?secret|vault[_-]?key|api[_-]?key|password|access[_-]?token)["']?\s*[:=]\s*["'`][\w.+/=-]{16,}/i,
];

export function checkPublicAsset(file, text) {
  if (!text.trim()) throw new Error(`${file}: empty asset`);
  for (const [index, line] of text.split("\n").entries()) {
    if (credential.some((pattern) => pattern.test(line))) {
      throw new Error(`${file}:${index + 1}: possible credential`);
    }
  }
}
