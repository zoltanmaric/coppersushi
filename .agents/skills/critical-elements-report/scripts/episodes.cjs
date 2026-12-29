// Timeline holds are in GIF centiseconds. Keep both ends of a run readable.
function plan(links) {
  if (!links.length) throw Error("Expected at least one map link");
  const urls = links.map((link) => new URL(link));
  const episodes = urls.map((url) => {
    const params = url.searchParams;
    const id = params.get("constraint");
    const ref = params.get("reference");
    if (
      url.origin !== "https://coppersushi.121gigawatts.org" ||
      !/^\/cnec\/\d{4}-\d{2}-\d{2}$/.test(url.pathname) ||
      url.pathname !== urls[0].pathname ||
      !/^\d+$/.test(params.get("interval") ?? "") ||
      !/^[A-Z]{2}$/.test(ref ?? "") ||
      (id !== null && !id.trim()) ||
      (id === "cap:PL" && ref !== "PL")
    )
      throw Error("Expected map links for one delivery day: " + url);
    const overview = new URL(url);
    overview.searchParams.delete("constraint");
    return { n: Number(params.get("interval")), ref, id, overview };
  });
  return episodes.map((item, i) => {
    const continues = (offset) => {
      const other = episodes[i + offset];
      return (
        other &&
        !other.id &&
        other.ref === item.ref &&
        other.n === item.n + offset
      );
    };
    const fast = !item.id && continues(-1) && continues(1);
    return { ...item, hold: fast ? 40 : 130 };
  });
}

module.exports = { plan };
