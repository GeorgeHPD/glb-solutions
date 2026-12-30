"""Normalized polygons and legacy rectangles, including their boundaries."""
import cv2
import numpy as np


def points(zone):
    if isinstance(zone, list) and len(zone) == 4 and not isinstance(zone[0], list):
        x, y, r, b = zone
        return [[x,y], [r,y], [r,b], [x,b]]
    return zone


def contains(zone, box):
    return cv2.pointPolygonTest(np.asarray(points(zone), dtype=np.float32),
                                ((box[0]+box[2])/2, box[3]), False) >= 0


def turn(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def intersects(a, b, c, d):
    for i in (0, 1):
        if max(a[i], b[i]) < min(c[i], d[i]) or max(c[i], d[i]) < min(a[i], b[i]):
            return False
    return turn(a,b,c)*turn(a,b,d) <= 0 and turn(c,d,a)*turn(c,d,b) <= 0


def validate_zone(zone):
    poly = points(zone)
    if not isinstance(poly, list) or not 3 <= len(poly) <= 64:
        raise ValueError
    for p in poly:
        if not isinstance(p, list) or len(p) != 2 or not all(
                type(v) in (float, int) and 0 <= v <= 1 for v in p):
            raise ValueError
    if poly is not zone and (zone[2]-zone[0] < .03 or zone[3]-zone[1] < .03):
        raise ValueError
    if len(set(map(tuple, poly))) != len(poly) or cv2.contourArea(np.asarray(poly, np.float32)) < .0005:
        raise ValueError
    edges = list(zip(poly, poly[1:] + poly[:1]))
    for i, (a, b) in enumerate(edges):
        for j in range(i+2, len(edges)):
            if i == 0 and j == len(edges)-1:
                continue
            if intersects(a, b, *edges[j]):
                raise ValueError
