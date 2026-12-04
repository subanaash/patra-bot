import { useCallback, useEffect, useState } from "react";

const parse = () => {
  const [name, param] = window.location.hash.replace(/^#\/?/, "").split("/");
  return { name: name || "home", param };
};

export default function useHashRoute() {
  const [route, setRoute] = useState(parse);

  useEffect(() => {
    const on = () => setRoute(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);

  const navigate = useCallback((to) => {
    window.location.hash = "/" + to;
  }, []);

  return [route, navigate];
}