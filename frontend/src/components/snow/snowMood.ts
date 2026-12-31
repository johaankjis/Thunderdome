import { useEffect } from 'react';

// A running fight asks for calm snow. This is only a wish about decoration: it carries no
// fight data, and nothing but the snow layer reads it.
let calmWishes = 0;

export function useCalmSnow(active: boolean): void {
  useEffect(() => {
    if (!active) {
      return undefined;
    }
    calmWishes += 1;
    return () => {
      calmWishes -= 1;
    };
  }, [active]);
}

export function snowShouldBeCalm(): boolean {
  return calmWishes > 0;
}
