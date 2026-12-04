"""Evaluate and invert a saved historical-plane thin-plate spline."""
import numpy as np

class AtlasTPS:
    def __init__(self, record, affine_report):
        edge = record.get('frame_edge_registration')
        self.frame_edges = FrameEdgeRegistration(edge) if edge else None
        self.centre=np.array(record['pixel_centre']);self.scale=record['pixel_scale'];self.plane_scale=record['plane_scale']
        self.knots=np.array(record['knots']);self.weights=np.array(record['kernel_weights']);self.tail=np.array(record['affine_tail'])
        self.affine_centre=np.array(affine_report['affine_plane_centre_fathoms']);self.affine=np.array(affine_report['affine_coefficients'])

    def forward(self, pixels, jacobian=False):
        if self.frame_edges is None:
            return self._project_reference(pixels, jacobian)
        registered = self.frame_edges.forward(pixels)
        if not jacobian:
            return self._project_reference(registered)
        plane, derivative = self._project_reference(registered, True)
        return plane, derivative @ self.frame_edges.jacobian(pixels)

    def _project_reference(self, pixels, jacobian=False):
        uv=(np.asarray(pixels)-self.centre)/self.scale
        dx=uv[:,None,0]-self.knots[None,:,0];dy=uv[:,None,1]-self.knots[None,:,1]
        r2=dx*dx+dy*dy;log=np.log(np.maximum(r2,1e-300))
        plane=(np.column_stack([np.ones(len(uv)),uv])@self.tail+(.5*r2*log)@self.weights)*self.plane_scale
        if not jacobian:return plane
        gx=(self.tail[1]+((log+1)*dx)@self.weights)*self.plane_scale/self.scale
        gy=(self.tail[2]+((log+1)*dy)@self.weights)*self.plane_scale/self.scale
        return plane,np.stack([gx,gy],axis=2)

    def inverse(self, plane):
        plane=np.asarray(plane)
        pixels=np.column_stack([np.ones(len(plane)),(plane-self.affine_centre)/100000])@self.affine
        for iteration in range(12):
            found,jac=self._project_reference(pixels,True);error=found-plane
            if np.max(abs(error))<1e-4:
                return self.frame_edges.inverse(pixels) if self.frame_edges else pixels
            det=jac[:,0,0]*jac[:,1,1]-jac[:,0,1]*jac[:,1,0]
            if np.any(abs(det)<1e-5):raise ValueError('TPS inverse encountered singular Jacobian')
            step=np.column_stack([(jac[:,1,1]*error[:,0]-jac[:,0,1]*error[:,1])/det,
                                  (-jac[:,1,0]*error[:,0]+jac[:,0,0]*error[:,1])/det])
            pixels-=np.clip(step,-500,500)
        raise ValueError('TPS inverse did not converge')


class FrameEdgeRegistration:
    """Map a cleaned scan boundary to reference edges within a narrow frame margin.

    Both sets of (pixel, line) polylines use the TPS input coordinate convention.
    The ends of the adjacent edges follow the corrected corners and taper back
    to their original positions. Outside the margin the map is the identity.
    """

    def __init__(self, record):
        self.width = float(record['taper_pixels'])
        self.active = set(record['active_edges'])
        self.edges = {}
        for side, axis in [('north', 0), ('east', 1), ('south', 0), ('west', 1)]:
            for kind in ('source', 'target'):
                points = np.asarray(record[kind][side], dtype=float)
                self.edges[side, kind] = points[np.argsort(points[:, axis])][:, [axis, 1-axis]].T
        if self.width <= 0 or not self.active <= {'north', 'east', 'south', 'west'}:
            raise ValueError('Invalid frame edge registration')

    def _at(self, side, kind, along):
        return np.interp(along, *self.edges[side, kind])

    def _weight(self, distance):
        t = np.clip(1 - distance / self.width, 0., 1.)
        return t*t*(3 - 2*t)

    def forward(self, points):
        x, y = np.asarray(points, dtype=float).T
        source = {s:self._at(s, 'source', y if s in ('east','west') else x)
                  for s in ('north','east','south','west')}
        weight = {s:self._weight(d) for s,d in (
            ('north',y-source['north']), ('east',source['east']-x),
            ('south',source['south']-y), ('west',x-source['west']))}
        # Constrain both coordinates at a shared corner, even if just one
        # of the two adjoining edges is active.
        for side,adjacent in [('east',('north','south')),('west',('north','south')),
                              ('north',('east','west')),('south',('east','west'))]:
            if side not in self.active:
                neighbour_weight = np.zeros_like(x)
                for other in adjacent:
                    if other in self.active:
                        neighbour_weight = np.maximum(neighbour_weight, weight[other])
                weight[side] *= neighbour_weight
        xx, yy = x, y
        # The target curves are evaluated at the corrected along-edge coordinate.
        for _ in range(3):
            new_x = x + sum(weight[s]*(self._at(s,'target',yy)-source[s]) for s in ('east','west'))
            yy = y + sum(weight[s]*(self._at(s,'target',new_x)-source[s]) for s in ('north','south'))
            xx = new_x
        return np.column_stack((xx,yy))

    def inverse(self, points):
        points = np.asarray(points, dtype=float)
        result = points.copy()
        for _ in range(16):
            error = points-self.forward(result)
            result += error
            if np.max(np.abs(error), initial=0.) < 1e-5:
                return result
        raise ValueError('Frame edge registration inverse did not converge')

    def jacobian(self, points):
        step = 1.e-3
        return np.stack([(self.forward(points+axis)-self.forward(points-axis))/(2*step)
                         for axis in step*np.eye(2)], axis=2)
