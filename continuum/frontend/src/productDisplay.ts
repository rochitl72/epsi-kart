// Deterministic, display-only Flipkart-style trimmings (rating, MRP,
// discount %, review count) derived from the product id so the same product
// always shows the same numbers across renders/sessions, without needing a
// backend field for purely cosmetic data.
function hashStr(s: string): number {
  let h = 0;
  for (let i = 0; i < s.length; i++) {
    h = (h * 31 + s.charCodeAt(i)) >>> 0;
  }
  return h;
}

export function rating(productId: string): number {
  const h = hashStr(productId);
  return Math.round((3.5 + (h % 14) / 10) * 10) / 10; // 3.5 - 4.8
}

export function reviewCount(productId: string): number {
  const h = hashStr(productId + "r");
  return 50 + (h % 4000);
}

export function mrp(priceInr: number, productId: string): number {
  const h = hashStr(productId + "m");
  const markup = 0.15 + (h % 25) / 100; // 15% - 40% over selling price
  return Math.round((priceInr * (1 + markup)) / 10) * 10;
}

export function discountPct(priceInr: number, productId: string): number {
  const m = mrp(priceInr, productId);
  return Math.round(((m - priceInr) / m) * 100);
}
