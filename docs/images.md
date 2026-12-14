# Images and scans

M4 adds image handling to `./scrub run`. Use generated examples only. Each successful release contains scrubbed OCR text in Markdown, relative links to rebuilt PNGs, and a manifest covering all the artifacts. An uncertain image stops the entire document, including otherwise readable pages.

## Inspect a release

Run [setup](ner.md#build-once) in the repository root. These two inputs are the same fictional print sample encoded in different formats.

```sh
umask 077
demo=$(mktemp -d)
printf '%s\n' 'synthetic: true' 'engagement_id: eng-print' > "$demo/config.yaml"
python3.12 -IS -c 'import os,sys; sys.stdout.buffer.write(os.urandom(32))' > "$demo/key"
./scrub run --engagement eng-print --config "$demo/config.yaml" \
  --key-file "$demo/key" --in tests/fixtures --out "$demo/result"
find "$demo/result/clean" -type f
```

Open both Markdown files and their adjacent `image-1.png` files locally. The owner and contact should have stable tokens across formats and opaque masks in the PNGs. The review date and labels should be unchanged. Each manifest lists the model revisions, token counts, artifact paths and SHA-256 digests. The vault and key must stay private. Remove the disposable example directory when done. For a check that cleans up automatically, run `make smoke`.

## How words become masks

1. [Intake](../scrubber/intake/__init__.py) extracts local images into the in-memory document with source parts or page references. The [decoder](../scrubber/ocr/codec.py) bounds the dimensions and pixel buffers. It checks PNG chunk boundaries and CRCs. No input metadata is copied into the output PNG.
2. [Layout analysis](../scrubber/ocr/layout.py) measures foreground ink against the dominant background. It checks horizontal bands and gaps, including a separate low-contrast check to catch faint text next to high-contrast headings. Blank pages, ambiguous geometry, large non-text regions and low confidence trigger quarantine.
3. [Bitmap recognition](../scrubber/ocr/bitmap.py) tries to match every stroke of an uppercase 5×7 fixed-pitch font at an integer scale. A unique exact match receives confidence 1. Otherwise [PaddleOCR](../scrubber/ocr/paddle.py) runs locally. The detector scores projected word regions. The English recognizer decodes full lines and aligns words to whitespace gaps. Giri uses the locked detection cutoffs of 0.3 and 0.6. The minimum emitted character probability for each word must reach 0.80. These are engineering checks, not calibrated probabilities of a safe release.
4. Each word has offsets in its Unicode line and an original-pixel box in top-left x, y, width, height coordinates. OCR blocks go through card preflight, rules, identity resolution, local name detection and the same engagement vault as text. No model receives the answer key. The exporter sees scrubbed blocks and safe references.
5. The [raster writer](../scrubber/ocr/redact.py) covers every affected word with opaque black pixels. Exact fixed-pitch glyphs allow masking part of a word. Multiword spans include intervening spaces. The writer draws a token in white if it fits at source size. Markdown always carries the token.
6. The [release gate](../scrubber/gate/images.py) reopens the staged PNG, requires a canonical encoding, repeats source recognition, verifies every mask pixel and compares every other pixel with the original. It removes verified masks from a temporary copy for residual OCR. The surviving characters must agree with the expected characters derived directly from text offsets. It also scans for cards, non-allowlisted email addresses and surviving sensitive strings. The gate checks the Markdown, links and manifest before publishing the directory. A failure leaves no partial release.

## What the gate measures

Run `make gate` or [evaluate a single seed](../README.md#reproduce-one-seed). M4 includes all 310 inputs. Of 93 raster cases, 88 should release and five should stop. The stops include two full cards, a faint page, a handwriting fixture and a person-image fixture.

- An independent [pixel scorer](../testpack/harness/images.py) reads the released bytes using the original benchmark glyph reader. It checks 264 sensitive boxes for at least 99% coverage and no readable leak. The 528 utility fields must stay readable in the image and Markdown. Their boxes are checked for at most 5% masking and exact pixel preservation.
- The original pack uses bitmap lettering. A separate pair of proportional print controls exercises the real detector and recognizer on [PNG](../tests/fixtures/print.png) and [JPEG](../tests/fixtures/print.jpg). The same synthetic sample was typeset on a 740 × 205 canvas with 34-point Arial and exported as opaque RGB and quality 0.95 JPEG. The checked-in pixels make replay independent of host fonts. The harness checks manually measured regions, cross-format token consistency and repeatability. These two encodings of one layout give limited evidence of generalization.
- [Regression tests](../tests/test_m4.py) cover dark and light backgrounds, font scales, shifted coordinates, malformed input, hidden metadata, low confidence, card stops, model failure, mixed PDF and Office files, and a swapped image with a forged hash. Additional controls reject pass-through pixels, missing artifacts and blanket redaction.

## Limits

| Input | Supported subset and limits |
|---|---|
| Screenshots | Horizontal, opaque, high-contrast text on a uniform background. PNG or JPEG, grayscale or RGB. No animation or alpha. Bounds include 16 million pixels per image and 100 million decoded bytes per document. |
| PDF | Native text plus direct, opaque image objects using 8-bit DeviceGray or DeviceRGB, with raw, simple Flate or JPEG streams. Scans are extracted at source resolution. Complex compositing, form objects, inline images and unsupported transforms are outside the supported subset. |
| Office | Local media in DOCX and PPTX. External image targets are rejected. Image-bearing spreadsheets, linked media and Docling picture references without local pixels are outside scope. |

The second OCR pass shares recognition code with the first pass. Both can miss the same characters. This is a text-focused prototype. It has no general photograph, face, signature or handwriting detector. Geometry checks route the stylized examples for review and can reject ordinary graphics. Decisions about dedicated face detection and final name thresholds remain open. There is no reviewer model yet. Do not use these results to authorize client processing.
