const PETAL = "M24 19.5C24 13 27 8.5 33 6.5C33 13 29.5 18 24 19.5Z";
const ANGLES = [0, 45, 90, 135, 180, 225, 270, 315];

export default function Logo({ size = 24, className = "" }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      fill="currentColor"
      aria-hidden="true"
      className={className}
    >
      {ANGLES.map((a) => (
        <path key={a} d={PETAL} transform={`rotate(${a} 24 24)`} />
      ))}
    </svg>
  );
}