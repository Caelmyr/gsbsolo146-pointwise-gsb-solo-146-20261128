# Selvedge

Selvedge is a local visible-light textile examination bench. It reads original inspection photography and a separate detector mask, supports fibre and seam observations in millimetres, and preserves the evidence behind saved findings.

## Start

Run `docker compose up --build -d` from this directory and open `http://127.0.0.1:8183/`. The published address is local to the workstation. `docker compose stop` leaves the named evidence volume intact. To shift the host port, set `SELVEDGE_PORT` before starting Compose.

A standalone run uses Python 3.11 and the packages in `requirements.lock`. Set `SELVEDGE_DATA` to a writable directory before running `python -m selvedge.web`. The service listens on port 8080 in the container and includes a `/health` endpoint.

## Examine a textile

- Open **Sampler S-07** for five clearly synthetic reference plates of the same cotton sampler. They include exposed backing, an irregular seam, historic dark needle marks, alternating woven ribs, colour change after dry cleaning, a grey target, and independent gaps in two source masks.
- Choose an original photograph or one of its comparison captures, then an examination tool. Select a point, trace or area directly on the image. The measurements retain the source support and original coordinates. Lines, areas and spacing use the imported millimetres per pixel.
- Record puncture locations, spacing, vulnerable yarn crossings, repeat stitch pitch and frayed edges. The warp direction and spectral plots describe visible fibre texture. Material and light measurements help separate backing, intact weave, dyes and unphotographed areas.
- Save useful findings, inspect their affected pixels, reproduce them from captures, sign a review or request retake, and export a plate, numeric grid, or PDF sheet. The evidence exchange can package original RGB, detector coverage and result files and verify or restore the handoff as its own examination.

## Matched-photo colour offset

- Use **Matched photo colour change** on two aligned captures of the same cloth when the lighting has changed. Draw the inspection area, plus one backing swatch and one dyed swatch that are measured in both originals.
- The device allows two possible offsets for a and two for b. All four combinations are tested jointly: a pair is usable only when it leaves both swatches inside the allowed swatch residual on the a/b plane. Offsets that fit one swatch alone are never combined into a pair; if no pair fits, the measurement stops with a swatch-conflict message.
- Choose **Swatch to favour** (backing or dyed) to pick between usable pairs, save the finding, and read the adopted a level, b level and offsets from the result.

## Paired dye direction

- Use **Dye reference match** with one original photo for the single-photo dye swatch comparison, exactly as before.
- Choose a second capture and the same two photos need a saved Matched photo colour change with both swatches. Mark the original dyed colour and the undyed backing to fix the towards-backing direction, then circle the area to inspect, the least move towards the backing and the allowed sideways move.
- Where the position has a measured colour in both originals, the calibrated a and b movement is read: only a component towards the backing that clears the required distance, with a perpendicular component inside the sideways tolerance, counts as evidence. A movement towards another colour, an off-axis movement, and a position with no colour in one original are reported separately.

Photos may be 8-bit PNG, TIFF, JPEG or WebP. A detector mask must be monochrome and match the oriented raster. Masks describe capture coverage. A physical opening still has measured pixels if the original camera could see the backing behind it. Source images are limited to 750,000 pixels, 1024 pixels per side and 18 MiB per upload.

Optical labels describe what the original RGB and sampled geometry support. Use the live specimen to establish conservation treatment and material strength.
