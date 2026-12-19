"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const data = JSON.parse($("data").textContent);
  const rows = data.findings;
  const priorities = {high: "High", review: "Review", note: "Note"};
  let level = "all";
  let visible = [];
  let selected = null;

  function node(tag, style = "", text) {
    const el = document.createElement(tag);
    if (style) el.className = style;
    if (text !== undefined) {
      el.textContent = String(text).replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f\u200e\u200f\u2028-\u202e\u2066-\u2069]/g,
        x => "\\u" + x.charCodeAt(0).toString(16).padStart(4, "0"));
    }
    return el;
  }
  function button(style, text, fn) {
    const el = node("button", style, text);
    el.type = "button";
    el.addEventListener("click", fn);
    return el;
  }
  function svg(tag, attrs) {
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [key, value] of Object.entries(attrs)) el.setAttribute(key, value);
    return el;
  }
  function marker(priority, showLabel = false) {
    const mark = node("span", "marker " + priority);
    const icon = svg("svg", {width: 15, height: 15, viewBox: "0 0 16 16", "aria-hidden": true});
    const shape = {
      high: "M8 1 16 15H0ZM7.3 5.8v4.5h1.4V5.8ZM7.2 11.5V13h1.6v-1.5Z",
      review: "M8 0 16 8 8 16 0 8ZM8 3 3 8l5 5 5-5Z",
      note: "M8 1a7 7 0 1 0 .001 0ZM7.3 7v5h1.4V7ZM7.2 4v1.5h1.6V4Z"
    };
    icon.append(svg("path", {d: shape[priority], fill: "currentColor", "fill-rule": "evenodd"}));
    mark.append(icon);
    if (showLabel) mark.append(priorities[priority]);
    return mark;
  }
  function count(n, singular) {
    return n + " " + singular + (n === 1 ? "" : "s");
  }
  function location(loc) {
    return loc.path + ":" + loc.line;
  }
  function displayRef(ref) {
    return /^[a-f0-9]{40,64}$/.test(ref) ? ref.slice(0, 10) : ref;
  }
  function snippet(loc, old) {
    const section = node("section", "snippet " + (old ? "old" : "new"));
    const label = node("div", "code-label");
    label.append(node("span", "", old ? "−  Before" : "+  After"));
    if (loc) label.append(node("span", "location", location(loc)));
    section.append(label, node("pre", loc ? "" : "missing",
      loc ? loc.text : old ? "No matching declaration before" : "No matching declaration after"));
    return section;
  }

  // Each bit is computed locally by the CLI for the displayed input tuple.
  function band(bits) {
    const chart = svg("svg", {class: "band", "aria-hidden": true, viewBox: "0 0 256 16", preserveAspectRatio: "none"});
    chart.append(svg("rect", {class: "empty", y: 4, width: 256, height: 8, rx: 1}));
    for (const match of bits.matchAll(/1+/g)) {
      chart.append(svg("rect", {class: "full", x: match.index, width: match[0].length, y: 2, height: 12}));
    }
    const cursor = svg("line", {class: "cursor", y1: 0, y2: 16});
    chart.append(cursor);
    return {chart, cursor};
  }
  function examplePanel(example) {
    const panel = node("section", "lab");
    const caption = node("div", "check-title");
    const isOutput = example.kind === "new_output";
    const inputs = node("div", "inputs");
    for (const [name, value] of Object.entries(example.inputs)) {
      inputs.append(node("code", "chip", name + " = " + value));
    }
    caption.append(node("h3", "", isOutput ? "Test a return value" : "Excluded input"), inputs);
    panel.append(caption);
    const controls = node("div", "controls");
    const range = node("input");
    const number = node("input");
    if (isOutput) {
      range.type = "range";
      number.type = "number";
      for (const input of [range, number]) {
        input.min = "0";
        input.max = "255";
        input.step = "1";
        input.value = String(example.result);
        input.setAttribute("aria-label", "Result from 0 to 255");
      }
      controls.append(node("span", "", "Result"), range, node("span", "limits", "0 – 255"), number);
      panel.append(controls);
    }
    const statements = [];
    const summary = node("span", "visually-hidden");
    summary.setAttribute("aria-live", "polite");
    for (const key of ["before", "after"]) {
      const line = node("div", "status" + (isOutput ? "" : " simple"));
      const verdict = node("span", "verdict");
      line.append(node("span", "", key === "before" ? "Before" : "After"));
      if (isOutput) {
        const bits = example[key];
        const {chart, cursor} = band(bits);
        line.append(chart, node("span", "values", count(bits.replaceAll("0", "").length, "value")));
        statements.push({bits, cursor, verdict});
      }
      line.append(verdict);
      panel.append(line);
      setVerdict(verdict, key === "before");
    }
    function setVerdict(el, yes) {
      el.className = "verdict " + (yes ? "yes" : "no");
      el.textContent = yes ? "Allowed" : "Excluded";
    }
    function update(val) {
      range.value = val;
      if (number.valueAsNumber !== val) number.value = val;
      number.setAttribute("aria-invalid", "false");
      for (const {bits, cursor, verdict} of statements) {
        cursor.setAttribute("x1", val + .5);
        cursor.setAttribute("x2", val + .5);
        setVerdict(verdict, bits[val] === "1");
      }
      summary.textContent = "Result " + val + ". Before: " + statements[0].verdict.textContent +
        ". After: " + statements[1].verdict.textContent + ".";
    }
    if (isOutput) {
      range.addEventListener("input", () => update(range.valueAsNumber));
      number.addEventListener("input", () => {
        if (number.validity.valid && Number.isInteger(number.valueAsNumber)) update(number.valueAsNumber);
        else number.setAttribute("aria-invalid", "true");
      });
      number.addEventListener("blur", () => update(range.valueAsNumber));
      update(example.result);
      panel.append(summary);
    }
    panel.append(node("p", "caveat", isOutput
      ? "Green marks permitted results from 0 to 255 for these inputs. The white line is your selection."
      : "This input meets the previous requirements and fails the revised ones."));
    panel.append(node("p", "caveat", "This model compares the written conditions. It does not run the program or check a proof."));
    return panel;
  }

  function noteText(row) {
    const text = [row.title + " · " + row.scope, row.detail];
    for (const [key, prefix] of [["before", "Before"], ["after", "After"]]) {
      const loc = row[key];
      if (loc) text.push(prefix + " (" + location(loc) + "):\n" + loc.text);
    }
    if (row.example) {
      const inputs = Object.entries(row.example.inputs).map(([k, v]) => k + "=" + v).join(", ");
      text.push("Example: " + (inputs || "no arguments") +
        (row.example.result === null ? " is now excluded." : " → result=" + row.example.result + " is newly allowed."));
    }
    return text.join("\n\n") + "\n\nSource comparison only. No program or proof was run.";
  }

  function renderRow(row, article, printing = false) {
    const top = node("div", "detail-top");
    const badges = node("div", "badges");
    badges.append(marker(row.severity, true), node("code", "", [row.kind, row.label].filter(Boolean).join(" ")));
    top.append(badges);
    if (!printing) {
      const pager = node("div", "pager");
      const pos = visible.indexOf(selected);
      const prev = button("", "‹", () => choose(visible[pos - 1], "Previous change"));
      const next = button("", "›", () => choose(visible[pos + 1], "Next change"));
      prev.disabled = pos === 0;
      next.disabled = pos === visible.length - 1;
      prev.setAttribute("aria-label", "Previous change");
      next.setAttribute("aria-label", "Next change");
      pager.append(node("span", "", (pos + 1) + " of " + visible.length), prev, next);
      top.append(pager);
    }
    const summary = node("div", "summary");
    const head = node("h2");
    head.append(node("code", "name", row.scope), node("span", "", row.title));
    summary.append(head, node("p", "", row.detail));
    const snippets = node("div", "snippets");
    snippets.append(snippet(row.before, true), snippet(row.after, false));
    article.replaceChildren(top, summary, snippets);
    if (row.example) article.append(examplePanel(row.example));
    if (printing) return;
    const actions = node("div", "actions");
    const feedback = node("span", "feedback");
    feedback.setAttribute("role", "status");
    const copy = button("copy", "Copy review note", async () => {
      const text = noteText(row);
      const manual = actions.querySelector("textarea");
      if (manual) manual.remove();
      try {
        await navigator.clipboard.writeText(text);
        feedback.textContent = "Copied";
      } catch {
        const input = node("textarea");
        input.readOnly = true;
        input.value = text;
        input.setAttribute("aria-label", "Review note to copy");
        actions.append(input);
        input.focus();
        input.select();
        feedback.textContent = "Copy the selected text.";
      }
    });
    actions.append(copy, feedback);
    article.append(actions);
  }

  function choose(index, focus) {
    if (!visible.includes(index)) return;
    selected = index;
    const old = $("list").querySelector("[aria-current]");
    if (old) old.removeAttribute("aria-current");
    const item = $("item-" + index);
    item.setAttribute("aria-current", "true");
    $("mobile").value = index;
    renderRow(rows[index], $("detail"));
    $("status").textContent = rows[index].scope + " " + rows[index].title + ". " + count(visible.length, "change") + ".";
    if (focus) {
      const pager = Array.from(document.querySelectorAll(".pager button"));
      const target = pager.find(p => p.getAttribute("aria-label") === focus && !p.disabled)
                  || pager.find(p => !p.disabled);
      if (target) target.focus({preventScroll: true});
    }
    try { history.replaceState(null, "", "#change-" + (index + 1)); } catch { /* Restricted file viewer. */ }
  }

  function filter() {
    const query = $("search").value.toLowerCase().trim();
    visible = [];
    for (const [index, row] of rows.entries()) {
      if (level !== "all" && row.severity !== level) continue;
      const text = [row.title, row.scope, row.kind, row.label, row.before?.path, row.after?.path,
                    row.before?.text, row.after?.text].join(" ").toLowerCase();
      if (text.includes(query)) visible.push(index);
    }
    for (const el of $("filters").children) el.setAttribute("aria-pressed", String(el.dataset.level === level));
    $("list").replaceChildren();
    $("mobile").replaceChildren();
    $("empty").hidden = visible.length > 0;
    $("browser").hidden = visible.length === 0;
    if (!visible.length) {
      $("status").textContent = "No changes in view.";
      $("empty").replaceChildren(node("h2", "", rows.length ? "No matching changes" : "No tracked changes"),
        node("p", "", rows.length ? "Try a different search or priority." : "Changes in function bodies alone are outside this review."));
      if (rows.length) $("empty").append(button("reset", "Clear filters", () => {
        $("search").value = "";
        level = "all";
        filter();
        $("search").focus();
      }));
      return;
    }
    for (const index of visible) {
      const row = rows[index];
      const item = button("item", "", () => choose(index));
      item.id = "item-" + index;
      const label = node("span", "item-text");
      label.append(node("code", "", row.scope), node("span", "subject", row.title),
                   node("span", "file", location(row.after || row.before)));
      item.append(marker(row.severity), node("span", "visually-hidden", priorities[row.severity]), label);
      $("list").append(item);
      const option = node("option", "", priorities[row.severity] + " · " + row.scope + " · " + row.title);
      option.value = index;
      $("mobile").append(option);
    }
    choose(visible.includes(selected) ? selected : visible[0]);
  }

  $("revisions").append(node("code", "", displayRef(data.base)), node("span", "", "→"), node("code", "", displayRef(data.head)));
  $("stats").textContent = count(data.scanned, "changed file") + " inspected · " + count(data.summary.examples, "example");
  for (const [key, label] of [["all", "All"], ["high", "High"], ["review", "Review"], ["note", "Notes"]]) {
    const choice = button("", "", () => { level = key; filter(); });
    choice.dataset.level = key;
    if (key !== "all") choice.append(marker(key));
    choice.append(label, node("span", "count", key === "all" ? rows.length : data.summary[key]));
    $("filters").append(choice);
  }
  $("search").addEventListener("input", filter);
  $("mobile").addEventListener("change", e => choose(Number(e.target.value)));
  $("download").addEventListener("click", () => {
    const link = node("a");
    link.download = "rattle-diff.json";
    link.href = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"}));
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 5000);
  });
  $("print").addEventListener("click", () => window.print());
  window.addEventListener("beforeprint", () => {
    const view = $("print-view");
    view.replaceChildren();
    if (!rows.length) view.append(node("h2", "", "No tracked changes"));
    for (const row of rows) {
      const article = node("article");
      renderRow(row, article, true);
      view.append(article);
    }
  });
  window.addEventListener("afterprint", () => $("print-view").replaceChildren());
  selected = Number(locationHash()) - 1;
  function locationHash() { return window.location.hash.match(/^#change-(\d+)$/)?.[1]; }
  filter();
  $("app").hidden = false;
})();
