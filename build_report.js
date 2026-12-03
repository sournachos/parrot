const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel, AlignmentType,
  ImageRun, Table, TableRow, TableCell, WidthType, BorderStyle, ShadingType,
} = require("docx");

const path = require("path");
const OUT = path.join(__dirname, "out");
const img = (f) => fs.readFileSync(`${OUT}/${f}`);

const FONT = "Calibri";
const ACCENT = "1F3864";

function h(text, level) { return new Paragraph({ heading: level, children: [new TextRun({ text })] }); }
function p(runs, opts = {}) {
  const children = (Array.isArray(runs) ? runs : [runs]).map((r) =>
    typeof r === "string" ? new TextRun({ text: r }) : new TextRun(r));
  return new Paragraph({ children, spacing: { after: 140, line: 276 }, ...opts });
}
function bullet(runs) {
  const children = (Array.isArray(runs) ? runs : [runs]).map((r) =>
    typeof r === "string" ? new TextRun({ text: r }) : new TextRun(r));
  return new Paragraph({ children, bullet: { level: 0 }, spacing: { after: 80, line: 276 } });
}
function figure(file, caption, w = 470, hgt) {
  const ratio = file.includes("fig4") ? 702 / 546 : 936 / 546;
  const height = hgt || Math.round(w / ratio);
  return [
    new Paragraph({
      alignment: AlignmentType.CENTER, spacing: { before: 120, after: 40 },
      children: [new ImageRun({ type: "png", data: img(file), transformation: { width: w, height } })],
    }),
    new Paragraph({
      alignment: AlignmentType.CENTER, spacing: { after: 180 },
      children: [new TextRun({ text: caption, italics: true, size: 18, color: "555555" })],
    }),
  ];
}

// ---- results table ---------------------------------------------------------
function cell(text, { bold = false, w = 2000, fill } = {}) {
  return new TableCell({
    width: { size: w, type: WidthType.DXA },
    margins: { top: 40, bottom: 40, left: 80, right: 80 },
    shading: fill ? { type: ShadingType.CLEAR, color: "auto", fill } : undefined,
    children: [new Paragraph({ children: [new TextRun({ text, bold, size: 18 })] })],
  });
}
const COLS = [2300, 1500, 2600, 1600, 1640];
function row(cells, header = false) {
  return new TableRow({
    tableHeader: header,
    children: cells.map((c, i) =>
      cell(c, { bold: header, w: COLS[i], fill: header ? ACCENT : undefined })),
  });
}
// header text white
function headerRow(cells) {
  return new TableRow({
    tableHeader: true,
    children: cells.map((c, i) => new TableCell({
      width: { size: COLS[i], type: WidthType.DXA },
      margins: { top: 40, bottom: 40, left: 80, right: 80 },
      shading: { type: ShadingType.CLEAR, color: "auto", fill: ACCENT },
      children: [new Paragraph({ children: [new TextRun({ text: c, bold: true, size: 18, color: "FFFFFF" })] })],
    })),
  });
}
const resultsTable = new Table({
  columnWidths: COLS,
  width: { size: COLS.reduce((a, b) => a + b, 0), type: WidthType.DXA },
  rows: [
    headerRow(["Scenario", "Defense", "Spoofs reaching the bus", "Attacker", "Defender"]),
    row(["E1 — baseline", "none", "121", "bus-off only after ~364 ms (chance collisions)", "reaches TEC 128 too"]),
    row(["E2 — Parrot", "Algorithm 1", "1 (triggers detection)", "bus-off @ 6.4 ms", "33 Dmessages, back to monitor @ 7.3 ms"]),
    row(["E3 — defender cost", "Parrot (E2 run)", "—", "—", "TEC 128 (briefly error-passive), recovers to 14"]),
    row(["E4 — rate sweep", "Parrot", "1 per run", "bus-off in 3.6–14.9 ms", "—"]),
    row(["E5 — false-positive", "Parrot, no attacker", "—", "—", "0 detections, max TEC = 0"]),
    row(["E6 — Chester", "Parrot ± Chester", "1 in both", "6.4 ms without, 8.1 ms with", "Chester: 15 ADmessages, TEC 0"]),
  ],
});

// ---- document --------------------------------------------------------------
const doc = new Document({
  creator: "Jose Rivera",
  title: "Parrot — CAN anti-spoofing defense (project report)",
  styles: {
    default: {
      document: { run: { font: FONT, size: 22 } },
      title: { run: { font: FONT, size: 40, bold: true, color: ACCENT }, paragraph: { spacing: { after: 80 } } },
      heading1: { run: { font: FONT, size: 28, bold: true, color: ACCENT }, paragraph: { spacing: { before: 260, after: 120 }, keepNext: true } },
      heading2: { run: { font: FONT, size: 23, bold: true, color: "2E2E2E" }, paragraph: { spacing: { before: 160, after: 80 }, keepNext: true } },
    },
  },
  sections: [{
    properties: { page: { size: { width: 12240, height: 15840 }, margin: { top: 1080, bottom: 1080, left: 1260, right: 1260 } } },
    children: [
      new Paragraph({ heading: HeadingLevel.TITLE, children: [new TextRun("Report — Cyber-Physical Systems and IoT Security")] }),
      p([{ text: "Reference paper: ", bold: true },
         { text: "Parrot, a software-only anti-spoofing defense system for the CAN bus.", italics: true }]),
      p([{ text: "Authors: ", bold: true }, "Jose Rivera and Daniel Carrasco Moreno."]),
      new Paragraph({
        spacing: { after: 160 },
        border: { bottom: { style: BorderStyle.SINGLE, size: 6, color: ACCENT, space: 6 } },
        children: [new TextRun({ text: "Testbed: custom bit-level CAN simulator (Python). Code: https://github.com/sournachos/parrot", size: 18, color: "555555" })],
      }),

      h("Objectives", HeadingLevel.HEADING_1),
      p("We implement and evaluate Parrot, a software-only defense that ejects a spoofing node from the CAN bus by exploiting CAN's own error-handling, rather than by adding cryptography or changing the bus. Because the defense operates entirely in the data-link layer — arbitration, bit monitoring, error flags, the Transmit/Receive Error Counters (TEC/REC) and the bus-off state — which SocketCAN's vcan0 (used in the ICSim lab) does not model, we first built a bit-level CAN simulator to serve as the testbed. Our concrete objectives were:"),
      bullet("reproduce a CAN masquerade/spoofing attack on an unauthenticated bus;"),
      bullet("implement Parrot's Algorithm 1 (Second-Strike) on the legitimate owner of an ID, and the assisting node Chester;"),
      bullet("measure whether and how quickly it forces the attacker to bus-off, at what cost to the defender, how sensitive it is to its burst length, and whether it produces false positives on legitimate traffic."),

      h("System Setup", HeadingLevel.HEADING_1),
      p([{ text: "Testbed (custom-made, described per the template's instructions). ", bold: true },
         "A discrete, bit-time model of one CAN segment at 500 kbit/s using standard 11-bit data frames, written from scratch in Python. We did not use vcan0 precisely because it forwards frames without modeling arbitration, error counters or bus-off, so Parrot's mechanism is invisible on it."]),
      p([{ text: "The simulator implements: ", bold: true },
         "the wired-AND bus (dominant 0 wins over recessive 1); full frame encoding (SOF, ID, RTR, control, data, CRC-15 with polynomial 0x4599, delimiters, ACK, EOF) with bit stuffing; bit-wise arbitration; bit monitoring (a transmitter that drives a recessive bit but reads back a dominant one loses arbitration inside the arbitration field, or detects a bit error after it); ISO 11898-1 active and passive error flags (an error-active node's flag aborts the frame and charges every transmitter; an error-passive node's flag is recessive and needs 14 free recessive bits to complete, otherwise a form error); automatic retransmission, interframe space and suspend-transmission timing; and the per-node counters — TEC += 8 on a transmit error, TEC -= 1 on success, with TEC > 127 → error-passive and TEC > 255 → bus-off."]),
      p([{ text: "Nodes. ", bold: true },
         "Attacker injects spoofed frames carrying a victim's ID at a fixed rate. EcuNode owns an ID and transmits periodically; with the defense enabled it runs Parrot Algorithm 1. Chester is a cooperating neighbour node."]),
      p([{ text: "Parrot Algorithm 1 (Second-Strike). ", bold: true },
         "The owner uses only what a real controller observes: completed frames and its own error counters. Detection: a completed frame carrying the owner's ID that it did not send raises suspectFound. Burst: the owner sends up to ND = 100 back-to-back Dmessages (own ID, all-0x00 payload) so that the attacker's next spoof starts in the same bit slot and collides with one; if none does, it stands down. Final strike: once the owner sees its own TEC reach error-passive — the attacker, charged symmetrically, is there too — and then wins a collision, it sends 15 final Dmessages, each starting before the attacker's Passive Error Flag can complete."]),
      p([{ text: "Chester. ", bold: true },
         "After observing error-aborted frames on a protected ID followed by a completed Dmessage, Chester sends 15 ADmessages (ID 0x022, DLC 7, data 0x00) back-to-back to keep the bus busy during the final strike."]),
      p([{ text: "Validation. ", bold: true },
         "A self-test suite of 13 tests checks the layer and the defense before any result is trusted — including bit stuffing never permitting six equal bits, lower ID winning arbitration, 16 active-error collisions driving both nodes to TEC = 128, the 17th collision breaking the symmetry, detection only on a foreign frame with the owner's ID, the burst → final → monitor sequence with exactly 15 final Dmessages, the burst standing down after ND, and Chester's frame format and activation. All 13 pass. Well-known tools used: Python 3 and matplotlib (figures only)."]),

      h("Experiments", HeadingLevel.HEADING_1),
      p([{ text: "The code accompanies this report and is available at ", },
         { text: "https://github.com/sournachos/parrot", bold: true },
         { text: ": experiments.py runs every scenario and writes the CSV traces and summary.json; make_plots.py renders the figures; selftest.py validates the layer. The scenarios were:" }]),
      bullet([{ text: "E1 — Baseline, no defense. ", bold: true }, "Owner 0x120 transmits periodically; attacker spoofs 0x120."]),
      bullet([{ text: "E2 — Parrot ON. ", bold: true }, "Same configuration with Algorithm 1 enabled."]),
      bullet([{ text: "E3 — Defender cost. ", bold: true }, "From the E2 run, the owner's own TEC: its peak, when it peaks, whether it leaves error-active, and where it ends."]),
      bullet([{ text: "E4 — Injection-rate sweep. ", bold: true }, "Time-to-bus-off as the attacker's injection rate varies from 83 to 1250 frames/s."]),
      bullet([{ text: "E5 — False positives. ", bold: true }, "Three legitimate ECUs, Parrot active on each, no attacker."]),
      bullet([{ text: "E6 — Chester. ", bold: true }, "E2 repeated with and without the assisting node."]),
      bullet([{ text: "E7 — Burst length. ", bold: true }, "ND ∈ {16, 32, 64, 100, 128} against attack periods of 0.8–20 ms."]),

      h("Results and Discussion", HeadingLevel.HEADING_1),
      resultsTable,
      new Paragraph({ spacing: { after: 60 } }),
      ...figure("fig1_attacker_tec.png", "Figure 1. Attacker TEC over time. With Parrot one spoof lands, then 16 aborted collisions, the 17th collision and 15 final Dmessages take the attacker to bus-off at 6.4 ms; without a defense it is only removed after ~364 ms by chance collisions."),
      ...figure("fig2_defender_collateral.png", "Figure 2. Cost to the defender. Active Error Flags charge the owner for every aborted collision: it reaches TEC 128 (briefly error-passive), wins the 17th collision and recovers to 14."),
      ...figure("fig3_time_to_busoff.png", "Figure 3. Time-to-bus-off versus injection rate: 3.6 ms at 1250 Hz to 14.9 ms at 83 Hz, always after exactly one landed spoof."),
      ...figure("fig4_spoof_success.png", "Figure 4. Spoofed frames delivered to the bus: 121 without a defense, 1 with Parrot.", 330, 257),
      ...figure("fig5_burst_nd.png", "Figure 5. Burst length ND versus attack period. When ND Dmessages (~87 bit-times each) do not outlast the attacker's period, nothing collides and every spoof lands.", 470, 255),

      h("Discussion", HeadingLevel.HEADING_2),
      p([{ text: "The attack works without the defense (E1). ", bold: true },
         "121 spoofed frames reach the bus. The attacker is only removed after ~364 ms, by chance collisions with the owner's own frames on the same ID, which also push the owner to TEC 128 — the direct consequence of CAN having no source authentication, and the same missing property that makes the ICSim replay lab succeed."]),
      p([{ text: "Parrot ejects the attacker after one spoof (E2, Figures 1 and 4). ", bold: true },
         "The first spoof lands at 1.0 ms and triggers detection. The burst collides with the next spoof: 16 aborted collisions take both nodes to TEC 128, the owner wins the 17th at 4.7 ms (127 vs 136), and its 15 final Dmessages each cut the attacker's Passive Error Flag short (136 + 15 × 8 = 256). The attacker is bus-off at 6.4 ms and the owner returns to monitoring at 7.3 ms after 33 Dmessages."]),
      p([{ text: "Parrot is not free for the defender (E3, Figure 2). ", bold: true },
         "Under ISO 11898-1 rules the owner is charged for every aborted collision, so it reaches TEC 128 — briefly error-passive — before the symmetry breaks, then recovers to 14. A defender that already carried errors would spend longer error-passive."]),
      p([{ text: "Rate scaling (E4, Figure 3) and false positives (E5). ", bold: true },
         "Bus-off takes 3.6 ms at 1250 Hz and 14.9 ms at 83 Hz, always after exactly one landed spoof; the time is dominated by waiting for the attacker's next spoof, while the collision-and-strike phase itself is a constant ~2.4 ms. With legitimate-only traffic and Parrot active on every ECU there are no detections, no bus-off, and all TECs remain 0."]),
      p([{ text: "Chester does not change the outcome in our model (E6). ", bold: true },
         "Chester activates once and sends its 15 ADmessages, but the attacker reaches bus-off either way — at 8.1 ms with Chester instead of 6.4 ms without, because Chester's ID 0x022 wins arbitration and its 7-byte frames are longer than the Dmessages they displace. Here the owner's own back-to-back Dmessages and the attacker's retransmissions already deliver every remaining error."]),
      p([{ text: "The burst must outlast the attack period (E7, Figure 5). ", bold: true },
         "A burst of ND Dmessages covers about ND × 87 bit-times. When that is shorter than the attacker's period, the burst ends before the next spoof, nothing collides and every spoof lands (ND = 16 against a 3 ms attacker: 400 spoofs). ND = 100 covers attackers down to ~57 Hz."]),
      p([{ text: "Why spoofing/replay worked at all. ", bold: true },
         "No authentication, no source address, no freshness — the same properties raised in the ICSim lab's discussion questions. A MAC with a freshness value (AUTOSAR SecOC) would defeat the spoof outright but imposes per-frame computation and payload overhead; Parrot needs no bus changes, which is the point of it being 'software-only.'"]),

      h("Limitations and critical evaluation", HeadingLevel.HEADING_2),
      bullet("Parrot is a second-strike defense: detection needs a completed spoofed frame, so one always lands."),
      bullet("ND is a real trade-off: a longer burst catches slower attackers but floods the bus with Dmessages for longer after every detection."),
      bullet("The defender must send Dmessages back-to-back. In additional runs, a defender whose controller needs 10 µs between its own frames (5 bit-times instead of the 3-bit interframe space) lost every race to the attacker's queued spoof and never collided with it; Chester, which only joins after the first aborted collisions, could not rescue it."),
      bullet("Error frames are represented by their counter effect and duration, not emitted bit-for-bit, and timing is event-level rather than analog CAN-H/CAN-L waveforms — appropriate for counter and bus-off dynamics, not for physical-layer effects."),
      bullet("Per the course guidance, these are testbed-quality limitations rather than defects: the mechanism, the thresholds and the scaling all match first-principles CAN behaviour, and the self-test suite confirms the layer before any result is read."),
    ],
  }],
});

Packer.toBuffer(doc).then((b) => {
  fs.writeFileSync(path.join(__dirname, "Parrot_Report.docx"), b);
  console.log("wrote Parrot_Report.docx", b.length, "bytes");
});
