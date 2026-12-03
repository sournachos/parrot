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
const COLS = [1450, 2350, 2100, 1050, 2690];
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
    headerRow(["Experiment", "Configuration", "Attacker bus-off (20 trials)", "Spoofs landed", "Notes"]),
    row(["Sanity", "no defense", "—", "200 / 200", "attack works without Parrot"]),
    row(["Sanity", "Parrot, no attacker", "—", "—", "0 detections, all TEC 0"]),
    row(["X1 (paper 1)", "Parrot on SJA1000 (31 µs)", "0 %", "200 (all)", "never collides; 4 µs already fails"]),
    row(["X2 (paper 2)", "Parrot on FPGA (3 µs)", "100 %, 6.2–11.4 ms (median 9.4)", "1", "owner peaks at TEC 128, never bus-off"]),
    row(["X3 (paper 3)", "SJA1000 + Chester ≤ 3.75 kHz", "0 %", "200 (all)", ""]),
    row(["X3 (paper 3)", "SJA1000 + Chester ≥ 3.9 kHz", "100 %, median 266–620 ms", "52–124", "threshold ≈ 3 846 Hz"]),
    row(["X4 (ours)", "lower-priority ECUs 0x100–0x300", "—", "—", "worst-case delay 0.09 ms → 5–8 ms (FPGA), 46–69 ms (Chester 8 kHz)"]),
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
      p("We implement and evaluate Parrot, a software-only defense that ejects a spoofing node from the CAN bus by turning CAN's own error handling against it, rather than by adding cryptography or changing the protocol. The defense lives entirely in the data-link layer — arbitration, bit monitoring, error flags, the Transmit/Receive Error Counters (TEC/REC) and bus-off — which SocketCAN's vcan0 (used in the ICSim lab) does not model, so we first built a bit-level CAN simulator as our testbed. Our objectives were:"),
      bullet("implement Parrot's Algorithm 1 (Second-Strike) and the assisting node Chester as described (Dmessages; ADmessages with ID 0x022, DLC 7, data 0x00);"),
      bullet("replicate the paper's three experiments at 1 Mbit/s with ID 0x00F and DLC 7: a slow SJA1000 defender (0 % bus-off), a fast FPGA defender (100 % bus-off), and Chester's assistance over a frequency sweep;"),
      bullet("add a fourth, critical experiment of our own — the latency Parrot imposes on lower-priority traffic — and evaluate honestly where the simulator and the defense fall short."),

      h("System Setup", HeadingLevel.HEADING_1),
      p([{ text: "Testbed (custom-made). ", bold: true },
         "A discrete bit-time model of one CAN segment with standard 11-bit data frames, written from scratch in Python. It implements the wired-AND bus (dominant 0 beats recessive 1); full frame encoding (SOF, ID, RTR, control, data, CRC-15 0x4599, delimiters, ACK, EOF) with bit stuffing; bit-wise arbitration and bit monitoring (driving recessive but reading dominant loses arbitration inside the arbitration field and is a bit error after it); ISO 11898-1 error flags — an error-active node's six dominant bits abort the frame and charge every transmitter, while an error-passive node's flag is recessive and needs 14 undisturbed recessive bits or it suffers a form error; automatic retransmission, the 3-bit interframe space and the 8-bit suspend-transmission penalty; and the counters (TEC += 8 per transmit error, −1 per success, error-passive above 127, bus-off above 255)."]),
      p([{ text: "Controller speed. ", bold: true },
         "Each node has a minimum turnaround between its own back-to-back frames: 31 µs for an SJA1000-class controller (the driver reloads its single transmit buffer) and 3 µs for an FPGA — just the interframe space at 1 Mbit/s."]),
      p([{ text: "Parrot Algorithm 1 (Second-Strike). ", bold: true },
         "The owner uses only what a real controller observes: completed frames and its own error counters. Detection: a completed frame with the owner's ID that it did not send raises suspectFound. Burst: up to ND = 100 back-to-back Dmessages (own ID, all-0x00 payload), so the attacker's next spoof starts in the same bit slot and collides; 16 collisions take both nodes to TEC 128. Final strike: seeing its own TEC turn error-passive, the owner knows the attacker is there too; it wins the 17th collision (127 vs 136) and sends 15 final Dmessages whose start-of-frames cut the attacker's passive flags short (136 + 15 × 8 = 256)."]),
      p([{ text: "Chester. ", bold: true },
         "A neighbour with a fast controller. A Dmessage or an error-aborted frame on the protected ID activates it for 20 ms (renewed by every further sign of the defense); while active it sends ADmessages (0x022, DLC 7, 0x00) at a chosen frequency. Because 0x022 loses arbitration to 0x00F, ADmessages only fill idle time."]),
      p([{ text: "Scenario. ", bold: true },
         "The owner sends its normal 0x00F frame every 10 ms. The attacker spoofs 0x00F (DLC 7) at 200 Hz with ±10 % timing jitter — a software-timed injector; the jitter also avoids artificial phase-locking with Chester's period. Each trial is 1 s of bus time with a seeded random phase, and each data point is 20 trials."]),
      p([{ text: "Validation. ", bold: true },
         "selftest.py runs 15 tests before any result is trusted — stuffing, arbitration, the 16-collision / 17th-collision symmetry breaking, passive-flag form errors, detection only on foreign frames, burst → final → monitor with exactly 15 final Dmessages, the burst standing down after ND, Chester's frame and activation, the SJA1000 / FPGA / Chester outcomes in miniature, and the jitter and latency telemetry. Continuous integration re-runs every experiment and checks the outcomes reported below. Well-known tools: Python 3, matplotlib (figures) and docx (this report)."]),

      h("Experiments", HeadingLevel.HEADING_1),
      p([{ text: "The code is available at ", },
         { text: "https://github.com/sournachos/parrot", bold: true },
         { text: ": experiments.py writes out/summary.json and the CSVs, make_plots.py renders the figures. The experiments were:" }]),
      bullet([{ text: "X1 — Slow defender (paper experiment 1). ", bold: true }, "Parrot on an SJA1000-class owner."]),
      bullet([{ text: "X2 — Fast defender (paper experiment 2). ", bold: true }, "Parrot on an FPGA-class owner."]),
      bullet([{ text: "X3 — Chester sweep (paper experiment 3). ", bold: true }, "SJA1000 owner plus Chester at 0.5–8 kHz."]),
      bullet([{ text: "X4 — Latency of lower-priority traffic (ours). ", bold: true }, "Three background ECUs (0x100 every 2 ms, 0x200 every 5 ms, 0x300 every 10 ms, DLC 8); worst-case queuing delay and missed periods with no attack, an undefended attack, Parrot on an FPGA, and SJA1000 + Chester at 4 and 8 kHz."]),
      bullet([{ text: "Sanity and supplementary. ", bold: true }, "No defense (spoofs land), no attacker (no detections), and burst length ND ∈ {16, 32, 64, 100, 256} against attack periods of 1–25 ms."]),

      h("Results and Discussion", HeadingLevel.HEADING_1),
      resultsTable,
      new Paragraph({ spacing: { after: 60 } }),
      ...figure("fig1_controller_speed.png", "Figure 1. Paper experiments 1 and 2. Left: attacker bus-off within 1 s over 20 trials. Right: attacker TEC in one trial each — the FPGA defender ejects the attacker ~7 ms after the first spoof; the SJA1000 defender never collides with it.", 600, 252),
      p([{ text: "The defender's controller decides everything (X1, X2). ", bold: true },
         "With an FPGA the owner's Dmessages go out every 3 µs, so whenever the attacker's next spoof becomes ready it starts in the same bit as a Dmessage and they collide; the attacker is bus-off within ~10 ms after exactly one landed spoof in all 20 trials. With an SJA1000 the owner needs 31 µs between its own frames: the attacker's queued spoof starts after the 3-bit interframe space, alone, and lands. No collision ever happens — 0 %, as in the paper — and Parrot keeps re-detecting (median 63 bursts per second) to no effect. The margin is a single bit: in extra runs a 4 µs turnaround already gives 0 %."]),
      ...figure("fig2_defender_cost.png", "Figure 2. Cost to the defender (FPGA trial). Every aborted collision also charges the owner: it reaches TEC 128, wins the 17th collision and then recovers by only one per successful frame.", 470, 274),
      p([{ text: "Parrot is not free for the defender. ", bold: true },
         "The owner reaches TEC 128 — briefly error-passive — before winning the 17th collision, then recovers by only 1 per successful frame: at a 10 ms period it is still at TEC ≈ 109 about 25 ms later and needs ~1 s to return to 0. A second attack inside that window would find the owner much closer to error-passive."]),
      ...figure("fig3_chester_sweep.png", "Figure 3. Paper experiment 3. Bus-off rate (green) and median time to bus-off (orange) for an SJA1000 defender assisted by Chester; the dashed line is the predicted threshold of one ADmessage per Dmessage cycle.", 470, 272),
      p([{ text: "Chester rescues a slow defender above a sharp threshold (X3). ", bold: true },
         "Chester's frames give the slow owner and the attacker's queued spoof a common start instant: both wait out an ADmessage, then start together and collide. A spoof that becomes ready just after a Dmessage still slips into the owner's 31 µs turnaround and lands, so Chester must fit one ADmessage into every Dmessage cycle: 113 (Dmessage) + 31 (turnaround) + 113 (ADmessage) + 3 (IFS) = 260 bit-times, i.e. ≈ 3 846 Hz. We measure 0 % at 3.75 kHz and 100 % at 3.9 kHz. Above it the attacker nets about +7 TEC per collision (+8, then its retransmission lands alone, −1) until error-passive; from there the owner/Chester interleave cuts its passive flags short — 1.3 ms at 8 kHz, but ~255 ms at 3.9 kHz where Chester barely covers every gap. The rescue is slow overall: median 266–620 ms and 52–124 landed spoofs, versus 9 ms and one spoof for an FPGA defender."]),
      ...figure("fig4_latency.png", "Figure 4. Custom experiment: worst-case queuing delay of three lower-priority ECUs (log scale). Parrot's bursts and Chester's ADmessages hold off every lower-priority ID.", 470, 240),
      p([{ text: "The defense costs other ECUs (X4). ", bold: true },
         "Dmessages carry the highest-priority ID on the bus, so a burst holds off all lower-priority traffic: with an FPGA defender the worst-case delay grows from 0.09 ms to 5.1–7.8 ms, and 0x100 (2 ms period) misses 34 periods across the 20 runs. Chester trades speed for load: at 4 kHz it leaves gaps (worst case 0.9–1.5 ms, no missed periods) but needs ~600 ms; at 8 kHz it fills every idle slot with 0x022, which outranks all three background IDs, for the ~270 ms the slow defense takes — worst-case delays of 46–69 ms and 3 477 missed periods. On a real vehicle network this is a bus-wide denial of service caused by the defender."]),
      ...figure("fig5_burst_nd.png", "Figure 5. Supplementary: burst length ND versus attack period (FPGA defender). When ND Dmessages (~116 µs each) do not outlast the attacker's period, nothing collides and every spoof lands.", 470, 255),
      p([{ text: "Burst length. ", bold: true },
         "A burst of ND Dmessages covers about ND × 116 µs. If the attacker's period is longer, the burst ends first and every spoof lands; ND = 100 covers 10 ms and ND = 256 covers 25 ms. A larger ND catches slower attackers but lengthens the blackout of X4 after every detection."]),
      p([{ text: "Why spoofing works at all. ", bold: true },
         "No authentication, no source address, no freshness — the same properties raised in the ICSim lab. A MAC with freshness (AUTOSAR SecOC) stops the spoof outright but costs computation and payload; Parrot needs no protocol change, which is its appeal."]),

      h("Critical evaluation: simulator simplifications", HeadingLevel.HEADING_2),
      bullet("Controller timing is one constant per node. A real SJA1000's turnaround depends on host interrupt latency and varies frame to frame. The 0 % / 100 % split is robust to this — 4 µs already loses every race — but Chester's threshold (≈ 3.85 kHz) moves with the turnaround."),
      bullet("Error frames are modelled by their effect and duration, not emitted bit by bit: no superposed flags, overload frames or REC subtleties beyond ±1."),
      bullet("No physical layer: no bit timing or sample point, propagation delay, noise, or CRC and stuff errors from interference."),
      bullet("Bus-off is permanent. Real controllers may auto-recover after 128 × 11 recessive bits (~1.4 ms at 1 Mbit/s); a recovering attacker would resume and Parrot would have to repeat the whole cycle, with its cost to the owner and to other traffic."),
      bullet("The attacker is simple: fixed rate with ±10 % jitter, automatic retransmission, no reaction to Dmessages. An adaptive attacker that times spoofs into a slow defender's turnaround would do at least as well."),
      bullet("Apart from phase and jitter the model is deterministic, so every point is 0 % or 100 %; hardware noise would smear Chester's threshold into a transition band."),

      h("Critical evaluation: Parrot's limitations", HeadingLevel.HEADING_2),
      bullet("Second strike only: detection needs a completed spoofed frame, so at least one always reaches every receiver — 52–124 with a slow defender."),
      bullet("It needs a controller within one bit-time of back-to-back transmission, or Chester; with SJA1000-class hardware alone it fails completely."),
      bullet("Dmessages are frames too: completed Dmessages deliver 0x00F with an all-zero payload to every receiver, and the owner's normal traffic is suppressed during the defense, so Parrot itself corrupts the signal it protects while it runs."),
      bullet("Bus load: bursts and ADmessages delay every lower-priority ID (X4), and Chester's ID must rank below the protected ID or it starves the defender."),
      bullet("Defender wear: the owner reaches TEC 128 and recovers slowly; repeated attacks erode its margin."),
      bullet("Tuning: ND, Chester's frequency and its activation window all trade coverage against bus load."),
      bullet("Per the course guidance, the simulator simplifications are testbed limitations rather than defects: thresholds, counter dynamics and the measured outcomes follow from first-principles CAN behaviour, and the self-tests confirm them."),
    ],
  }],
});

Packer.toBuffer(doc).then((b) => {
  fs.writeFileSync(path.join(__dirname, "Parrot_Report.docx"), b);
  console.log("wrote Parrot_Report.docx", b.length, "bytes");
});
