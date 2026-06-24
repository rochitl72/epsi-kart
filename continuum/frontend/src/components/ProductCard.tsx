import { useState } from "react";
import { Product } from "../api";
import { discountPct, mrp, rating, reviewCount } from "../productDisplay";
import { Heart, Star } from "./Icons";

function Illustration({ product }: { product: Product }) {
  // Upgraded placeholder: soft studio backdrop + floor shadow, used whenever
  // there's no real photo yet or a real photo fails to load. This emoji is
  // deliberate product-art (a stand-in image), not interface chrome.
  return (
    <div
      className="w-full h-44 flex items-center justify-center relative overflow-hidden"
      style={{ background: `radial-gradient(circle at 50% 35%, ${product.color}3d, #ffffff 75%)` }}
    >
      <span className="text-6xl drop-shadow-sm" style={{ filter: "drop-shadow(0 10px 8px rgba(0,0,0,0.15))" }}>
        {product.emoji}
      </span>
      <div
        className="absolute bottom-3 left-1/2 -translate-x-1/2 w-20 h-3 rounded-full opacity-20"
        style={{ background: "radial-gradient(ellipse, #000 0%, transparent 70%)" }}
      />
    </div>
  );
}

export default function ProductCard({
  product, onOpen, onAddToCart, onToggleWishlist, inWishlist,
}: {
  product: Product;
  onOpen: () => void;
  onAddToCart: () => void;
  onToggleWishlist: () => void;
  inWishlist: boolean;
}) {
  const [imgFailed, setImgFailed] = useState(false);
  const showPhoto = !!product.image_url && !imgFailed;
  const r = rating(product.id);
  const reviews = reviewCount(product.id);
  const m = mrp(product.price_inr, product.id);
  const pct = discountPct(product.price_inr, product.id);

  return (
    <div className="border border-slate-200 dark:border-line rounded-md overflow-hidden bg-white dark:bg-panel/60 hover:shadow-lg dark:hover:shadow-black/40 transition-shadow group">
      <button onClick={onOpen} className="w-full h-44 relative block bg-white dark:bg-panel">
        {showPhoto ? (
          <img
            src={product.image_url!}
            alt={product.name}
            onError={() => setImgFailed(true)}
            className="w-full h-44 object-cover"
          />
        ) : (
          <Illustration product={product} />
        )}
        <span
          onClick={(e) => { e.stopPropagation(); onToggleWishlist(); }}
          className={`absolute top-2 right-2 w-7 h-7 rounded-full flex items-center justify-center backdrop-blur-sm bg-white/80 dark:bg-black/40 ${inWishlist ? "text-rose-500" : "text-slate-400 dark:text-slate-300"}`}
        >
          <Heart size={15} filled={inWishlist} />
        </span>
        {pct >= 20 && (
          <span className="absolute top-2 left-2 bg-emerald-700 text-white text-[10px] font-semibold px-1.5 py-0.5 rounded">
            {pct}% OFF
          </span>
        )}
      </button>
      <div className="p-2.5">
        <button onClick={onOpen} className="text-left w-full">
          <p className="text-sm font-medium text-slate-800 dark:text-slate-100 line-clamp-1">{product.name}</p>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 capitalize">{product.category}</p>
          <div className="flex items-center gap-1.5 mt-1">
            <span className="bg-emerald-700 text-white text-[10px] font-semibold px-1.5 py-0.5 rounded flex items-center gap-0.5">
              {r} <Star size={10} />
            </span>
            <span className="text-[10px] text-slate-400 dark:text-slate-500">({reviews.toLocaleString("en-IN")})</span>
          </div>
          <div className="flex items-baseline gap-1.5 mt-1">
            <span className="text-base font-semibold text-slate-900 dark:text-slate-100">₹{product.price_inr.toLocaleString("en-IN")}</span>
            {pct > 0 && (
              <>
                <span className="text-[11px] text-slate-400 dark:text-slate-500 line-through">₹{m.toLocaleString("en-IN")}</span>
                <span className="text-[11px] text-emerald-600 dark:text-emerald-400 font-medium">{pct}% off</span>
              </>
            )}
          </div>
          <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-0.5">Free delivery</p>
        </button>
        <button
          onClick={onAddToCart}
          className="w-full mt-2 text-xs font-semibold tracking-wide px-2.5 py-1.5 rounded bg-[#fb641b] text-white hover:bg-[#e05a17] transition"
        >
          ADD TO CART
        </button>
      </div>
    </div>
  );
}
