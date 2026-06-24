import { useEffect, useState } from "react";
import {
  Persona, Product, StylistResult, forceEvaluate, getRecommended, getShopHome, getShopProduct, getShopProducts,
  getShopState, getStylist, postShopEvent,
} from "../api";
import ProductCard from "./ProductCard";
import { discountPct, mrp, rating, reviewCount } from "../productDisplay";
import { ArrowLeft, Bag, Cart, Heart, Search, Sparkle, Star } from "./Icons";

const CATEGORIES = [
  { key: "men", label: "Men" }, { key: "women", label: "Women" },
  { key: "kids", label: "Kids" }, { key: "unisex", label: "Unisex" },
];

type View = "home" | "category" | "product" | "cart" | "wishlist" | "search";

export default function Shop({
  customerId, persona, customerLabel, displayLang: _displayLang, onLangChange: _onLangChange,
}: {
  customerId: string;
  persona?: Persona;
  customerLabel: string;
  displayLang?: string;
  onLangChange?: (lang: string) => void;
}) {
  const [view, setView] = useState<View>("home");
  const [category, setCategory] = useState("all");
  const [home, setHome] = useState<any>(null);
  const [allProducts, setAllProducts] = useState<Product[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [selected, setSelected] = useState<{ product: Product; similar: Product[] } | null>(null);
  const [cart, setCart] = useState<Product[]>([]);
  const [wishlist, setWishlist] = useState<Product[]>([]);
  const [toast, setToast] = useState<string | null>(null);
  const [stylistLook, setStylistLook] = useState<StylistResult | null>(null);
  const [recommended, setRecommended] = useState<Product[]>([]);
  const [searchTerm, setSearchTerm] = useState("");
  const [searchResults, setSearchResults] = useState<Product[]>([]);

  function flash(msg: string) {
    setToast(msg);
    setTimeout(() => setToast(null), 1800);
  }

  function refreshState() {
    getShopState(customerId).then((s) => { setCart(s.cart); setWishlist(s.wishlist); });
  }

  useEffect(() => { refreshState(); }, [customerId]);
  useEffect(() => { getShopProducts("all").then((d) => setAllProducts(d.products)); }, []);

  useEffect(() => {
    if (view === "home") {
      getShopHome().then(setHome);
      getStylist(customerId).then(setStylistLook);
      getRecommended(customerId).then((d) => setRecommended(d.products));
    }
    if (view === "category") getShopProducts(category).then((d) => setProducts(d.products));
  }, [view, category, customerId]);

  const wishlistIds = new Set(wishlist.map((p) => p.id));

  async function openProduct(id: string) {
    await postShopEvent(customerId, "view", id);
    const d = await getShopProduct(id);
    setSelected(d);
    setView("product");
  }

  function refreshTaste() {
    getRecommended(customerId).then((d) => setRecommended(d.products));
    getStylist(customerId).then(setStylistLook);
  }

  async function addToCart(p: Product) {
    await postShopEvent(customerId, "add_to_cart", p.id);
    refreshState();
    refreshTaste();
    flash(`Added "${p.name}" to cart — Foresight is watching.`);
  }

  async function toggleWishlist(p: Product) {
    const type = wishlistIds.has(p.id) ? "wishlist_remove" : "wishlist_add";
    await postShopEvent(customerId, type, p.id);
    refreshState();
    refreshTaste();
  }

  async function removeFromCart(p: Product) {
    await postShopEvent(customerId, "remove_from_cart", p.id);
    refreshState();
  }

  async function checkout() {
    await postShopEvent(customerId, "checkout");
    refreshState();
    flash("Order placed. No agent action needed — you already converted.");
    setView("home");
  }

  async function nudgeAgent() {
    await forceEvaluate(customerId);
    flash("Requested an immediate evaluation — see the WhatsApp tab or Dashboard.");
  }

  function runSearch(q: string) {
    setSearchTerm(q);
    if (!q.trim()) return;
    const lower = q.toLowerCase();
    const results = allProducts.filter(
      (p) => p.name.toLowerCase().includes(lower) || p.tags.some((t) => t.includes(lower)) || p.category.includes(lower)
    );
    setSearchResults(results);
    setView("search");
  }

  const grid = (list: Product[]) => (
    <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-5 gap-3">
      {list.map((p) => (
        <ProductCard key={p.id} product={p} onOpen={() => openProduct(p.id)} onAddToCart={() => addToCart(p)}
          onToggleWishlist={() => toggleWishlist(p)} inWishlist={wishlistIds.has(p.id)} />
      ))}
    </div>
  );

  return (
    <div className="rounded-lg overflow-hidden border border-slate-300 dark:border-line">
      {/* Flipkart-style top bar -- brand blue stays constant across themes */}
      <div className="bg-[#2874f0] px-4 py-2.5">
        <div className="flex items-center gap-4">
          <button onClick={() => setView("home")} className="flex items-center gap-1.5 leading-none shrink-0">
            <Bag size={20} className="text-white" />
            <span className="flex flex-col items-start">
              <span className="text-white text-xl font-bold italic">Epsi Kart</span>
              <span className="text-[10px] text-yellow-300 italic -mt-0.5">Explore <span className="text-white">Fashion+</span></span>
            </span>
          </button>
          <div className="flex-1 relative">
            <input
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && runSearch(searchTerm)}
              placeholder="Search for kurtas, sarees, jerseys and more"
              className="w-full rounded-sm px-3 py-2 text-sm outline-none text-slate-800 bg-white"
            />
            <button onClick={() => runSearch(searchTerm)} className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#2874f0]">
              <Search size={16} />
            </button>
          </div>
          <div className="flex items-center gap-4 shrink-0 text-white text-sm">
            <button onClick={() => setView("wishlist")} className="flex items-center gap-1.5">
              <Heart size={16} filled={wishlist.length > 0} /> <span>{wishlist.length}</span>
            </button>
            <button onClick={() => setView("cart")} className="flex items-center gap-1.5 font-medium">
              <Cart size={17} /> Cart {cart.length > 0 && <span>({cart.length})</span>}
            </button>
          </div>
        </div>
      </div>
      {/* category row */}
      <div className="bg-white dark:bg-panel border-b border-slate-200 dark:border-line px-4 flex items-center gap-6 text-sm text-slate-700 dark:text-slate-300 overflow-x-auto shadow-sm relative z-10">
        {CATEGORIES.map((c) => (
          <button
            key={c.key}
            onClick={() => { setCategory(c.key); setView("category"); }}
            className={`py-2.5 whitespace-nowrap ${view === "category" && category === c.key ? "border-b-2 border-[#2874f0] text-[#2874f0] font-medium" : "hover:text-[#2874f0]"}`}
          >
            {c.label}
          </button>
        ))}
        <span className="text-[11px] text-slate-400 dark:text-slate-500 ml-auto py-2.5">Shopping as {customerLabel}</span>
      </div>

      {toast && <div className="bg-amber-50 dark:bg-amber-500/10 text-amber-800 dark:text-amber-300 text-xs px-4 py-2 border-b border-amber-200 dark:border-amber-500/20">{toast}</div>}

      <div className="p-4 min-h-[60vh] bg-[#f1f3f6] dark:bg-ink">
        {view === "home" && home && (
          <>
            {home.hero && (
              <div className="rounded-md p-5 mb-5 text-white" style={{ background: "linear-gradient(135deg, #2874f0, #1a56c4)" }}>
                <p className="text-[11px] uppercase tracking-wide text-yellow-300">{home.hero.label} is live right now</p>
                <h2 className="text-xl font-bold mt-1">{home.hero.theme}</h2>
                <p className="text-xs text-blue-100 mt-1">
                  Merchandising reads the (virtual) calendar — change the date in the Dashboard's Time Machine and this changes too.
                </p>
              </div>
            )}
            <SectionLabel>Featured for this occasion</SectionLabel>
            <div className="mb-5">{grid(home.hero_products ?? [])}</div>

            {stylistLook && stylistLook.items.length > 0 && (
              <div className="rounded-md border border-purple-200 dark:border-purple-500/30 p-4 mb-5 bg-gradient-to-br from-purple-50 to-fuchsia-50 dark:from-purple-500/10 dark:to-fuchsia-500/5 shadow-sm">
                <p className="text-[11px] uppercase tracking-wide text-purple-600 dark:text-purple-400 mb-1.5 flex items-center gap-1.5">
                  <Sparkle size={12} /> AI Stylist — composed for {customerLabel}
                </p>
                <div className="flex flex-wrap gap-3 mb-2">
                  {stylistLook.items.map((it) => (
                    <div key={it.id} className="flex items-center gap-2 border border-purple-200 dark:border-purple-500/30 rounded-md px-2.5 py-1.5 bg-white/80 dark:bg-panel shadow-sm hover:shadow-md transition-shadow">
                      <span className="text-xl">{it.emoji}</span>
                      <div>
                        <p className="text-xs text-slate-700 dark:text-slate-200">{it.name}</p>
                        <p className="text-[10px] text-slate-500 dark:text-slate-400">₹{it.price_inr.toLocaleString("en-IN")}</p>
                      </div>
                      <button onClick={() => addToCart(it)} className="text-[10px] text-purple-600 dark:text-purple-400 ml-1 font-medium">Add</button>
                    </div>
                  ))}
                </div>
                <p className="text-xs text-slate-600 dark:text-slate-400">{stylistLook.rationale} <span className="text-slate-400 dark:text-slate-500">({stylistLook.source})</span></p>
              </div>
            )}

            {recommended.length > 0 && (
              <>
                <SectionLabel hint="embedding similarity, not tags">Recommended for you</SectionLabel>
                <div className="mb-5">{grid(recommended)}</div>
              </>
            )}

            <SectionLabel>Trending tags right now</SectionLabel>
            <div className="flex flex-wrap gap-2">
              {home.trending?.map((t: any) => (
                <span key={t.tag} className="text-xs border border-slate-300 dark:border-line bg-white dark:bg-panel rounded-full px-2.5 py-1 text-slate-600 dark:text-slate-300">
                  #{t.tag} <span className="text-slate-400 dark:text-slate-500">· {t.score}</span>
                </span>
              ))}
            </div>
          </>
        )}

        {view === "category" && grid(products)}
        {view === "search" && (
          <>
            <p className="text-xs text-slate-500 dark:text-slate-400 mb-3">{searchResults.length} results for "{searchTerm}"</p>
            {searchResults.length === 0 ? <p className="text-sm text-slate-500 dark:text-slate-400">No matches — try "saree", "ipl", "winter".</p> : grid(searchResults)}
          </>
        )}

        {view === "product" && selected && (
          <div className="bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 rounded-md p-5 shadow-sm grid grid-cols-1 md:grid-cols-2 gap-6">
            <ProductHero product={selected.product} />
            <div>
              <button onClick={() => setView("home")} className="text-xs text-slate-400 dark:text-slate-500 mb-2 flex items-center gap-1"><ArrowLeft size={12} /> Back</button>
              <h2 className="text-xl font-semibold text-slate-800 dark:text-slate-100">{selected.product.name}</h2>
              <p className="text-sm text-slate-500 dark:text-slate-400 capitalize mb-2">{selected.product.category}</p>
              <div className="flex items-center gap-2 mb-2">
                <span className="bg-emerald-700 text-white text-xs font-semibold px-1.5 py-0.5 rounded flex items-center gap-1">{rating(selected.product.id)} <Star size={11} /></span>
                <span className="text-xs text-slate-400 dark:text-slate-500">{reviewCount(selected.product.id).toLocaleString("en-IN")} ratings</span>
              </div>
              <div className="flex items-baseline gap-2 mb-4">
                <span className="text-2xl font-semibold text-slate-900 dark:text-slate-100">₹{selected.product.price_inr.toLocaleString("en-IN")}</span>
                <span className="text-sm text-slate-400 dark:text-slate-500 line-through">₹{mrp(selected.product.price_inr, selected.product.id).toLocaleString("en-IN")}</span>
                <span className="text-sm text-emerald-600 dark:text-emerald-400 font-medium">{discountPct(selected.product.price_inr, selected.product.id)}% off</span>
              </div>
              <div className="flex gap-2 mb-4">
                <button onClick={() => addToCart(selected.product)} className="px-5 py-2.5 rounded-sm bg-[#fb641b] text-white text-sm font-semibold">
                  ADD TO CART
                </button>
                <button onClick={() => toggleWishlist(selected.product)} className="px-4 py-2.5 rounded-sm border border-slate-300 dark:border-line text-sm text-slate-700 dark:text-slate-300 flex items-center gap-1.5">
                  <Heart size={14} filled={wishlistIds.has(selected.product.id)} /> {wishlistIds.has(selected.product.id) ? "Wishlisted" : "Wishlist"}
                </button>
              </div>
              <div className="flex flex-wrap gap-1.5 mb-4">
                {selected.product.tags.map((t) => (
                  <span key={t} className="text-[11px] border border-slate-200 dark:border-line rounded-full px-2 py-0.5 text-slate-500 dark:text-slate-400">#{t}</span>
                ))}
              </div>
              {selected.similar.length > 0 && (
                <>
                  <h4 className="text-xs uppercase text-slate-400 dark:text-slate-500 mb-2">You might also like</h4>
                  <div className="grid grid-cols-3 gap-2">
                    {selected.similar.map((p) => (
                      <ProductCard key={p.id} product={p} onOpen={() => openProduct(p.id)} onAddToCart={() => addToCart(p)}
                        onToggleWishlist={() => toggleWishlist(p)} inWishlist={wishlistIds.has(p.id)} />
                    ))}
                  </div>
                </>
              )}
            </div>
          </div>
        )}

        {view === "cart" && (
          <div className="bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 rounded-md p-5 shadow-sm">
            <h2 className="text-lg font-semibold mb-3 text-slate-800 dark:text-slate-100">Your Cart</h2>
            {cart.length === 0 && <p className="text-sm text-slate-500 dark:text-slate-400">Your cart is empty. Add an item and wait roughly seven seconds without checking out — Foresight will notice.</p>}
            <div className="space-y-2 mb-4">
              {cart.map((p) => (
                <div key={p.id} className="flex items-center justify-between border border-slate-200 dark:border-line rounded-md p-2.5">
                  <span className="text-sm text-slate-700 dark:text-slate-300">{p.emoji} {p.name}</span>
                  <div className="flex items-center gap-3">
                    <span className="text-sm text-slate-900 dark:text-slate-100 font-medium">₹{p.price_inr.toLocaleString("en-IN")}</span>
                    <button onClick={() => removeFromCart(p)} className="text-xs text-red-500 dark:text-red-400">Remove</button>
                  </div>
                </div>
              ))}
            </div>
            {cart.length > 0 && (
              <div className="flex gap-2">
                <button onClick={checkout} className="px-5 py-2.5 rounded-sm bg-[#fb641b] text-white text-sm font-semibold">
                  PLACE ORDER
                </button>
                <button onClick={nudgeAgent} className="px-4 py-2.5 rounded-sm border border-[#2874f0] text-[#2874f0] text-sm">
                  Evaluate Now
                </button>
              </div>
            )}
          </div>
        )}

        {view === "wishlist" && (
          <div className="bg-gradient-to-br from-white to-slate-50 dark:from-panel dark:to-panel/30 rounded-md p-5 shadow-sm">
            <h2 className="text-lg font-semibold mb-3 text-slate-800 dark:text-slate-100">Your Wishlist</h2>
            {wishlist.length === 0 ? <p className="text-sm text-slate-500 dark:text-slate-400">Nothing wishlisted yet.</p> : grid(wishlist)}
          </div>
        )}
      </div>
    </div>
  );
}

function SectionLabel({ children, hint }: { children: React.ReactNode; hint?: string }) {
  return (
    <h3 className="text-sm font-semibold text-slate-700 dark:text-slate-300 mb-2">
      {children} {hint && <span className="text-slate-400 dark:text-slate-500 text-xs font-normal lowercase">({hint})</span>}
    </h3>
  );
}

function ProductHero({ product }: { product: Product }) {
  const [failed, setFailed] = useState(false);
  if (product.image_url && !failed) {
    return <img src={product.image_url} alt={product.name} onError={() => setFailed(true)} className="w-full h-72 object-cover rounded-md" />;
  }
  return (
    <div
      className="h-72 rounded-md flex items-center justify-center text-8xl"
      style={{ background: `radial-gradient(circle at 50% 35%, ${product.color}3d, #fff 75%)` }}
    >
      {product.emoji}
    </div>
  );
}
