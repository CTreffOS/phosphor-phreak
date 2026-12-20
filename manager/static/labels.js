// How the page names places and stands.

export function placeLabel(place) {
  return place.name ? `Place ${place.number} · ${place.name}` : `Place ${place.number}`;
}
