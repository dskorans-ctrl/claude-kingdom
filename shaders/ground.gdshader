shader_type canvas_item;
// Pixel-art ground: one shaded "art pixel" per mask texel (Ground.CELL world px).

uniform sampler2D path_mask : filter_nearest;
uniform sampler2D field_mask : filter_nearest;
uniform sampler2D plaza_mask : filter_nearest;
uniform vec2 cells = vec2(256.0);
uniform float seed = 0.0;
uniform float winter = 0.0;
uniform vec4 grass[5] : source_color;
uniform vec4 dirt[5] : source_color;
uniform vec4 speck[3] : source_color;
uniform vec4 field[3] : source_color;

float h(vec2 p) {
	return fract(sin(dot(p, vec2(127.1, 311.7)) + seed * 17.0) * 43758.5453);
}

float vn(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	return mix(mix(h(i), h(i + vec2(1.0, 0.0)), f.x), mix(h(i + vec2(0.0, 1.0)), h(i + vec2(1.0, 1.0)), f.x), f.y);
}

vec4 pick5(vec4 pal[5], float t) {
	int i = clamp(int(floor(t * 5.0)), 0, 4);
	return pal[i];
}

void fragment() {
	vec2 c = floor(UV * cells);
	vec2 uvc = (c + 0.5) / cells;
	float pm = texture(path_mask, uvc).r;
	float fm = texture(field_mask, uvc).r;
	float zm = texture(plaza_mask, uvc).r;
	float r = h(c);
	// large soft patches + fine dither, quantised to the palette
	float n = vn(c / 40.0) * 0.62 + vn(c / 12.0) * 0.28 + r * (winter > 0.5 ? 0.08 : 0.16);
	vec4 col = pick5(grass, clamp(n - 0.08, 0.0, 0.999));
	// grass blades: short vertical darker/lighter strokes
	if (winter < 0.5 && h(vec2(c.x, floor(c.y / 2.0))) > 0.93) {
		col = pick5(grass, clamp(n + 0.25, 0.0, 0.999));
	}
	if (r > (winter > 0.5 ? 0.995 : 0.992)) {
		col = speck[int(h(c + 3.1) * 2.99)];
	}
	if (fm > 0.5) {
		// iso crop rows running along the diagonal
		float row = mod(c.x * 0.5 + c.y, 4.0);
		col = row < 1.0 ? dirt[1] : (row < 2.0 ? dirt[2] : field[int(h(c) * 2.99)]);
		if (winter > 0.5) {
			col = row < 1.0 ? dirt[4] : grass[3 + int(r * 1.99)];
		}
	}
	bool on_path = pm > 0.9 || (pm > 0.4 && vn(c / 3.0) > 0.5);
	if (on_path) {
		float d = vn(c / 7.0) * 0.75 + r * (winter > 0.5 ? 0.12 : 0.25);
		col = pm > 0.9 ? pick5(dirt, 0.25 + d * 0.7) : dirt[0 + int(r * 1.99)];
		if (winter > 0.5 && pm > 0.9 && r > 0.93) {
			col = grass[3];
		}
	}
	if (zm > 0.5) {
		// cobbles: 3x2 stones with dark mortar
		vec2 s = vec2(floor((c.x + mod(floor(c.y / 2.0), 2.0) * 1.5) / 3.0), floor(c.y / 2.0));
		bool mortar = mod(c.x + mod(floor(c.y / 2.0), 2.0) * 1.5, 3.0) < 0.6 || mod(c.y, 2.0) < 0.5 && h(s) > 0.5;
		float t = h(s * 1.7);
		col = mortar ? dirt[0] : mix(dirt[2], dirt[4], t);
		if (winter > 0.5 && !mortar && t > 0.55) {
			col = grass[4];
		}
	}
	COLOR = vec4(col.rgb, 1.0);
}
