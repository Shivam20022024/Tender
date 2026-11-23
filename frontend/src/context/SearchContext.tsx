import { createContext, useContext, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";

interface SearchValue {
  query: string;
  setQuery: (query: string) => void;
  inputRef: RefObject<HTMLInputElement>;
}

const SearchContext = createContext<SearchValue | null>(null);

/** Global tender search shared by the top bar, Overview and Tender listings. */
export function SearchProvider({ children }: { children: ReactNode }) {
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);
  const value = useMemo(() => ({ query, setQuery, inputRef }), [query]);
  return <SearchContext.Provider value={value}>{children}</SearchContext.Provider>;
}

export function useSearch(): SearchValue {
  const value = useContext(SearchContext);
  if (!value) throw new Error("useSearch must be used inside SearchProvider");
  return value;
}
