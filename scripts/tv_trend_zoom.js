/* Zoom the active TradingView chart so it shows its last N trend changes.
 *
 * Evaluated in the page by scripts/capture_tv_chart.sh (`tv ui eval`) for Weekly
 * captures; the shell substitutes __TREND_CHANGES__, __MIN_BARS__ and
 * __RIGHT_OFFSET__ first. Returns a JSON string: {ok:true, ...} after zooming,
 * {ok:false, reason} when the caller should fall back to a fixed range.
 *
 * Pivots come from the "ZigZag Multi [TradingFinder] Trend & Wave Lines" study's
 * HH/HL/LH/LL labels. A label's x is an index into the study's _indexes list,
 * which holds the pivot's bar index (-2000000 = older than the loaded bars);
 * verified 2026-12-05 against an exact high/low price match on 33 EURUSD pivots.
 *
 * Trend change = break of structure: in an uptrend the first LL flips it down,
 * in a downtrend the first HH flips it up; HL and LH never flip it. The view
 * starts at the swing pivot where the move into the Nth-last flip began, so all
 * N trends that followed are fully visible.
 */
(function () {
  var N = __TREND_CHANGES__, MIN_BARS = __MIN_BARS__, RIGHT_OFFSET = __RIGHT_OFFSET__, PAD = 3;
  try {
    var cw = window.TradingViewApi._activeChartWidgetWV.value()._chartWidget;
    var model = cw.model();
    var bars = model.mainSeries().bars();
    var first = bars.firstIndex(), last = bars.lastIndex();
    var sources = model.model().dataSources();
    // The TAW layout can hold more than one ZigZag study (some hidden): use the
    // one with the most structure pivots.
    var best = null, nZig = 0;
    for (var i = 0; i < sources.length; i++) {
      var s = sources[i], name = '';
      if (!s.metaInfo) continue;
      try { var m = s.metaInfo(); name = m.description || m.shortDescription || ''; } catch (e) {}
      if (name.indexOf('ZigZag') !== 0 || !s._graphics || !s._graphics._indexes) continue;
      nZig++;
      var found = {};
      try {
        var coll = s._graphics._primitivesCollection.dwglabels.get('labels');
        [false, true].forEach(function (ov) {
          var c = coll.get(ov);
          if (c && c._primitivesDataById) c._primitivesDataById.forEach(function (v) {
            var t = (v.t || '').trim();
            if (t === 'HH' || t === 'HL' || t === 'LH' || t === 'LL') found[v.x] = t;
          });
        });
      } catch (e) {}
      if (!best || Object.keys(found).length > Object.keys(best.byX).length) best = { idx: s._graphics._indexes, byX: found };
    }
    if (!best) return JSON.stringify({ ok: false, reason: 'no ZigZag study' });
    var idx = best.idx, byX = best.byX;
    var xs = Object.keys(byX).map(Number).sort(function (a, b) { return a - b; });
    if (xs.length < 4) return JSON.stringify({ ok: false, reason: 'only ' + xs.length + ' pivots in ' + nZig + ' ZigZag studies' });
    var piv = xs.map(function (x) { return { t: byX[x], bar: idx[x] }; });

    var regime = null, flips = [];
    for (var k = 0; k < piv.length; k++) {
      var nr = piv[k].t === 'HH' ? 'up' : piv[k].t === 'LL' ? 'down' : null;
      if (nr && nr !== regime) {
        if (regime !== null) flips.push({ k: k, bar: piv[k].bar, to: nr });
        regime = nr;
      }
    }
    var loaded = flips.filter(function (f) { return f.bar >= first; });
    var from, note;
    if (loaded.length >= N) {
      var f1 = loaded[loaded.length - N];
      var origin = f1.k > 0 ? piv[f1.k - 1].bar : f1.bar;
      from = (origin >= first ? origin : f1.bar) - PAD;
      note = 'last ' + N + ' trend changes';
    } else {
      from = first;   // fewer changes in the loaded history: show all of it
      note = 'only ' + loaded.length + ' trend changes in ' + (last - first + 1) + ' bars';
    }
    from = Math.max(first, Math.min(from, last - MIN_BARS + 1));
    var ts = model.timeScale();
    ts.zoomToBarsRange(from, last);
    ts.setRightOffset(RIGHT_OFFSET);
    var t = function (b) { var v = bars.valueAt(b); return v ? new Date(v[0] * 1000).toISOString().slice(0, 10) : null; };
    return JSON.stringify({
      ok: true, note: note, bars: last - from + 1, from: t(from),
      changes: loaded.slice(-N).map(function (f) { return t(f.bar) + ' ' + (f.to === 'up' ? 'up' : 'down'); })
    });
  } catch (e) {
    return JSON.stringify({ ok: false, reason: String(e && e.message || e) });
  }
})()
