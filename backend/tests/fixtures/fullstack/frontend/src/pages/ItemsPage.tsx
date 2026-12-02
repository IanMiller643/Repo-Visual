import { useEffect, useState } from "react";

export const ItemsPage = () => {
  const [items, setItems] = useState([]);
  useEffect(() => {
    // calls the API directly -> component-direct-fetch finding
    fetch("/api/v1/items/").then((r) => r.json()).then(setItems);
  }, []);
  return <ul>{items.length}</ul>;
};
